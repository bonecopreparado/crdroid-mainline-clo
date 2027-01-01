#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compila a política SELinux inteira do r8q com a do crDroid, sem a build Android.

    tools/check_sepolicy.py --workspace WS [--vars ARQUIVO] [--cil SAÍDA]

Junta os mesmos arquivos, na mesma ordem e com as mesmas definições de
system/sepolicy/build/soong/policy.go, e usa o checkpolicy de external/selinux, que
aceita os ioctls de 32 bits do Android. Leva segundos, contra horas da ROM. Precisa
de m4, make, cc, flex e bison.

Além de compilar, confere na política final quem pode gravar nas partições sensíveis
(WRITERS) e as permissões de que os patches do r8q dependem (NEEDS).

As pastas, as flags da release e a regra de ashmem são as que o build/make do crDroid
resolve para lineage_r8q-cp2a. Se o produto mudar, elas envelhecem: --vars lê os
valores da build, no formato NOME='valor' de soong_ui --dumpvars-mode, e é assim que
tools/build_rom.sh chama.

Não cobre: file_contexts, seapp_contexts e a divisão por versão do Treble. A build da
ROM continua sendo a prova final.
"""

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SYSTEM = "system/sepolicy"
R8Q = "device/samsung/r8q"

# O grupo power-hints troca o Power HAL, e a política dele só entra com esta escolha.
HINTS_CHOICE = "TARGET_POWER_HAL := perfmgr-lineage"
HINTS_POLICY = "device/lineage/sepolicy/libperfmgr/vendor"
HINTS_NEEDS = {("hal_power_default", "cgroup", "file", "write"): "dicas de CPU"}

PRODUCT = {
    "SYSTEM_EXT_PUBLIC_SEPOLICY_DIRS": "device/lineage/sepolicy/common/public",
    "SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS": """
        device/mainline/common/sepolicy/private
        device/lineage/sepolicy/libion/system_ext/private
        device/samsung/r8q/sepolicy/system_ext/private
        device/lineage/sepolicy/common/private""",
    "BOARD_VENDOR_SEPOLICY_DIRS": f"""
        external/minigbm-upstream/cros_gralloc/sepolicy
        device/mainline/common/sepolicy/vendor/minigbm
        {HINTS_POLICY}
        hardware/linaro/libpm/sepolicy/thermal
        device/mainline/common/optional/thermal-hal_linaro-libpm/sepolicy
        device/mainline/common/sepolicy/vendor
        hardware/mainline/qcom/power-off-alarm/sepolicy/vendor
        hardware/sony/timekeep/sepolicy/vendor
        device/mainline/qcom-common/soc/sm8250/sepolicy/vendor
        device/mainline/qcom-common/sepolicy/vendor
        device/lineage/sepolicy/libion/vendor
        device/samsung/r8q/sepolicy/vendor
        device/samsung/r8q/sepolicy/vendor/lineage
        device/lineage/sepolicy/common/dynamic
        device/lineage/sepolicy/common/vendor""",
    "TARGET_RESTRICTS_ASHMEM_USAGE": "true",
}
# As flags da política que a cp2a deixa desligadas. As outras estão ligadas.
OFF = {
    "RELEASE_AVF_ENABLE_MICROFUCHSIA",
    "RELEASE_BLUETOOTH_SOCKET_SERVICE",
    "RELEASE_SEPOLICY_RESTRICT_KERNEL_KEYRING_SEARCH",
    "RELEASE_UNLOCKED_STORAGE_API",
}

# policyConfOrder, em policy.go. O checkpolicy exige esta ordem.
ORDER = """flagging_macros security_classes initial_sids access_vectors global_macros neverallow_macros
mls_macros mls_decl mls policy_capabilities te_macros ioctl_defines ioctl_macros nlmsg_defines nlmsg_macros
*.te roles_decl roles users initial_sid_contexts fs_use genfs_contexts port_contexts""".split()

# Quem pode gravar em cada dispositivo de bloco fora do init e do ueventd, que criam
# os nós. O fsck pode, mas a fstab monta EFS e persist só para leitura e sem check.
WRITERS = {
    "vendor_efs_block_device": {"fsck"},
    "vendor_persist_block_device": {"fsck"},
    "modem_block_device": {"sdx55_sahara"},
}

NEEDS = {("hal_usb_default", "sysfs_usbcore", "file", "write"): "trava de USB"}


def product_values(workspace, dump):
    """O que o produto resolve: da build, quando ela informa, ou o que foi anotado aqui."""
    flags = re.findall(r'"(RELEASE_[A-Z0-9_]+)"', (workspace / SYSTEM / "flagging/Android.bp").read_text())
    if dump:
        values = dict(re.findall(r"^(\w+)='(.*)'$", dump.read_text(), re.M))
        if missing := sorted({*PRODUCT, *flags} - set(values)):
            raise SystemExit(f"{dump}: falta {', '.join(missing)}")
        return values
    values = {**PRODUCT, **{f: str(f not in OFF).lower() for f in flags}}
    if HINTS_CHOICE not in (workspace / R8Q / "device.mk").read_text().splitlines():
        values["BOARD_VENDOR_SEPOLICY_DIRS"] = values["BOARD_VENDOR_SEPOLICY_DIRS"].replace(HINTS_POLICY, "")
    return values


def build_files(workspace):
    text = (workspace / SYSTEM / "Android.bp").read_text()
    block = re.search(r'name: "se_build_files",\s*srcs: \[(.*?)\]', text, re.S).group(1)
    return re.findall(r'"([^"]+)"', block)


def sources(workspace, patterns, folders):
    out = [workspace / SYSTEM / "flagging/flagging_macros"]
    for folder in folders:
        path = workspace / folder
        if not path.is_dir():
            raise SystemExit(f"falta {folder}")
        for pattern in patterns:
            out += sorted(p for p in path.glob(pattern) if p.is_file())

    def rank(path):
        name = "*.te" if path.name == "attributes" or path.suffix == ".te" else path.name
        return ORDER.index(name) if name in ORDER else len(ORDER)

    return sorted(out, key=rank)


def compile_policy(args, tmp, name, variant, recovery=False, vendor_only=False, extra=None):
    """Devolve o texto do erro, vazio quando compila."""
    product = {name: value.split() for name, value in args.product.items()}
    if vendor_only:  # o vendor só enxerga o que a plataforma declara público
        folders = [f"{SYSTEM}/public", f"{SYSTEM}/reqd_mask"] + product["SYSTEM_EXT_PUBLIC_SEPOLICY_DIRS"]
    else:
        folders = [f"{SYSTEM}/public", f"{SYSTEM}/private"] + product["SYSTEM_EXT_PUBLIC_SEPOLICY_DIRS"] + product["SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS"]
    folders += [f"{SYSTEM}/vendor"] + product["BOARD_VENDOR_SEPOLICY_DIRS"]
    files = sources(args.workspace, args.patterns, folders)
    if extra:
        rule = tmp / f"{name}.te"
        rule.write_text(extra + "\n")
        files.insert(next(i for i, p in enumerate(files) if p.suffix == ".te"), rule)
    split = "false" if recovery else "true"
    defines = {
        "mls_num_sens": 1, "mls_num_cats": 1024, "target_arch": "arm64", "target_with_asan": "false",
        "target_with_dexpreopt": "true", "target_with_native_coverage": "false", "target_build_variant": variant,
        "target_full_treble": split, "target_compatible_property": split, "target_treble_sysprop_neverallow": "true",
        "target_enforce_sysprop_owner": "true", "target_exclude_build_test": "false",
        "target_requires_insecure_execmem_for_swiftshader": "false", "target_enforce_debugfs_restriction": "true",
        "target_recovery": str(recovery).lower(), "target_board_api_level": "202604",
        "target_restricts_ashmem_usage": args.product["TARGET_RESTRICTS_ASHMEM_USAGE"] or "false",
    }  # fmt: skip
    defines.update({f"target_flag_{f}": v or "false" for f, v in args.product.items() if f.startswith("RELEASE_")})
    newline = tmp / "newline"
    m4 = ["m4", "--fatal-warnings", *(f"-D{k}={v}" for k, v in defines.items()), "-s"]
    m4 += [str(p) for source in files for p in (source, newline)]
    conf = tmp / f"{name}.conf"
    with conf.open("w") as out:
        run = subprocess.run(m4, stdout=out, stderr=subprocess.PIPE, text=True)
    if run.returncode:
        return run.stderr.strip()
    mode = ["-C"] if vendor_only else []
    command = [args.checkpolicy, *mode, "-M", "-c", "30", "-o", tmp / f"{name}.bin", conf]
    run = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    conf.unlink()
    return (run.stdout.strip() or "erro sem mensagem") if run.returncode else ""


def parse_cil(text):
    stack = [[]]
    for token in re.findall(r"\(|\)|[^\s()]+", re.sub(r"(?m)^;.*$", "", text)):
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(token)
    return stack[0]


def load_policy(cil):
    """(tipos, quem), em que quem(alvo, classe, permissões) resolve os atributos."""
    rules = parse_cil(cil)
    types = {r[1] for r in rules if r[0] == "type"}
    attributes = {}

    def resolve(node):
        if isinstance(node, str):
            return attributes.get(node, {node})
        if node and node[0] == "and":
            return resolve(node[1]) & resolve(node[2])
        if node and node[0] == "or":
            return resolve(node[1]) | resolve(node[2])
        if node and node[0] == "not":
            return types - resolve(node[1])
        if node and node[0] == "all":
            return types
        return set().union(*map(resolve, node)) if node else set()

    for rule in rules:
        if rule[0] == "typeattributeset":
            attributes[rule[1]] = resolve(rule[2])
    allow = [r for r in rules if r[0] == "allow"]

    def who(target, kind, permissions):
        hit = [r for r in allow if r[3][0] == kind and permissions & set(r[3][1]) and target in resolve(r[2])]
        return set().union(*(resolve(r[1]) for r in hit))

    return types, who


def make_checkpolicy(workspace, tmp):
    """Compila o checkpolicy do Android a partir de uma cópia, sem tocar no workspace."""
    source = tmp / "selinux"
    source.mkdir()
    for part in ("libsepol", "checkpolicy"):
        subprocess.run(["cp", "-a", workspace / "external/selinux" / part, source / part], check=True)
    sepol = source / "libsepol"
    log = tmp / "selinux.log"
    with log.open("w") as out:
        for command in (
            ["make", "-C", sepol / "src", "-j4", "CFLAGS=-O2 -w", "libsepol.a"],
            ["make", "-C", source / "checkpolicy", "-j4", f"CFLAGS=-O2 -w -I{sepol}/include", f"LDFLAGS=-L{sepol}/src",
             f"LIBSEPOLA={sepol}/src/libsepol.a", "LDLIBS_LIBSEPOLA=-l:libsepol.a", "checkpolicy"],
        ):  # fmt: skip
            if subprocess.run(command, stdout=out, stderr=out).returncode:
                raise SystemExit("o checkpolicy não compilou:\n" + "\n".join(log.read_text().splitlines()[-15:]))
    return source / "checkpolicy/checkpolicy"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--checkpolicy", type=Path, help="binário já compilado de external/selinux")
    ap.add_argument("--vars", type=Path, help="valores do produto escritos por soong_ui --dumpvars-mode")
    ap.add_argument("--cil", type=Path, help="grava a política final da variante user em CIL")
    args = ap.parse_args()
    args.workspace = args.workspace.resolve()
    args.patterns = build_files(args.workspace)
    args.product = product_values(args.workspace, args.vars)
    hints = HINTS_POLICY in args.product["BOARD_VENDOR_SEPOLICY_DIRS"].split()
    needs = NEEDS | (HINTS_NEEDS if hints else {})

    with tempfile.TemporaryDirectory(prefix="r8q-sepolicy-") as name:
        tmp = Path(name)
        (tmp / "newline").write_text("\n")
        args.checkpolicy = args.checkpolicy or make_checkpolicy(args.workspace, tmp)
        cases = {
            "user": dict(variant="user"),
            "userdebug": dict(variant="userdebug"),
            "eng": dict(variant="eng"),
            "recovery-user": dict(variant="user", recovery=True),
            "recovery-userdebug": dict(variant="userdebug", recovery=True),
            "vendor-so-publico": dict(variant="user", vendor_only=True),
            # Controles: precisam falhar.
            "controle-neverallow": dict(variant="user", extra="allow untrusted_app sysfs_usbcore:file write;"),
            "controle-privado": dict(variant="user", vendor_only=True, extra="allow hal_usb_default apex_art_data_file:file read;"),
        }
        failures = 0
        with concurrent.futures.ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            jobs = {n: pool.submit(compile_policy, args, tmp, n, **c) for n, c in cases.items()}
            for case, job in jobs.items():
                error = job.result()
                ok = bool(error) == case.startswith("controle-")
                failures += not ok
                print(f"{'OK    ' if ok else 'FALHOU'} {case}: {error.splitlines()[0][:200] if error else 'compila'}")

        if (tmp / "user.bin").exists():
            command = [args.checkpolicy, "-b", "-C", "-M", "-o", tmp / "user.cil", tmp / "user.bin"]
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cil = (tmp / "user.cil").read_text()
            if args.cil:
                args.cil.write_text(cil)
            types, who = load_policy(cil)
            for kind, allowed in WRITERS.items():
                found = who(kind, "blk_file", {"write", "append"}) - {"init", "ueventd"}
                ok = kind in types and found == allowed
                failures += not ok
                print(f"{'OK    ' if ok else 'FALHOU'} gravam em {kind}: {', '.join(sorted(found)) or 'ninguém'}"
                      + ("" if ok else f" (esperado: {', '.join(sorted(allowed)) or 'ninguém'})"))  # fmt: skip
            for (source, target, kind, permission), reason in needs.items():
                ok = source in who(target, kind, {permission})
                failures += not ok
                print(f"{'OK    ' if ok else 'FALHOU'} {source} {permission} {target} ({reason})")
    print("APROVADO" if not failures else f"REPROVADO: {failures} falha(s)")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
