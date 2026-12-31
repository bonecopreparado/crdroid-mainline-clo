#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compila a política SELinux inteira do r8q com a do crDroid, sem a build Android.

    tools/check_sepolicy.py --workspace WS [--off FLAG ...] [--cil SAÍDA]

Junta os mesmos arquivos, na mesma ordem e com as mesmas definições de
system/sepolicy/build/soong/policy.go, e usa o checkpolicy de external/selinux, que
aceita os ioctls de 32 bits do Android. Leva segundos, contra horas da ROM. Precisa
de m4, make, cc, flex e bison.

Além de compilar, confere na política final quem pode gravar nas partições sensíveis
(WRITERS) e as permissões de que os patches do r8q dependem (NEEDS).

Não cobre: file_contexts, seapp_contexts, a divisão por versão do Treble e os
valores reais das flags da release, que ficam em build/release. O padrão é toda flag
ligada; --off desliga uma. A build da ROM continua sendo a prova final.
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
LINEAGE = "device/lineage/sepolicy/common"
COMMON = "device/mainline/common"
QCOM = "device/mainline/qcom-common"
R8Q = "device/samsung/r8q"

PLATFORM = [f"{SYSTEM}/public", f"{SYSTEM}/private"]
SYSTEM_EXT_PUBLIC = [f"{LINEAGE}/public"]
SYSTEM_EXT_PRIVATE = [f"{COMMON}/sepolicy/private", f"{R8Q}/sepolicy/system_ext/private", f"{LINEAGE}/private"]
VENDOR = [
    f"{SYSTEM}/vendor",
    f"{COMMON}/sepolicy/vendor",
    f"{COMMON}/sepolicy/vendor/minigbm",
    f"{COMMON}/optional/thermal-hal_linaro-libpm/sepolicy",
    f"{QCOM}/sepolicy/vendor",
    f"{QCOM}/soc/sm8250/sepolicy/vendor",
    "hardware/mainline/qcom/power-off-alarm/sepolicy/vendor",
    "hardware/linaro/libpm/sepolicy/thermal",
    "external/minigbm-upstream/cros_gralloc/sepolicy",
    f"{R8Q}/sepolicy/vendor",
    f"{R8Q}/sepolicy/vendor/lineage",
    f"{LINEAGE}/dynamic",
    f"{LINEAGE}/vendor",
]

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

# O grupo power-hints troca o Power HAL, e a política dele só entra com esta escolha.
HINTS_CHOICE = "TARGET_POWER_HAL := perfmgr-lineage"
HINTS_POLICY = "device/lineage/sepolicy/libperfmgr/vendor"
HINTS_NEEDS = {("hal_power_default", "cgroup", "file", "write"): "dicas de CPU"}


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
    if vendor_only:  # o vendor só enxerga o que a plataforma declara público
        folders = [f"{SYSTEM}/public", f"{SYSTEM}/reqd_mask"] + SYSTEM_EXT_PUBLIC + VENDOR
    else:
        folders = PLATFORM + SYSTEM_EXT_PUBLIC + SYSTEM_EXT_PRIVATE + VENDOR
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
        "target_recovery": str(recovery).lower(), "target_restricts_ashmem_usage": "false",
        "target_board_api_level": "202604",
    }  # fmt: skip
    defines.update({f"target_flag_{f}": str(f not in args.off).lower() for f in args.flags})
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
    ap.add_argument("--off", action="append", default=[], help="flag de release desligada")
    ap.add_argument("--cil", type=Path, help="grava a política final da variante user em CIL")
    args = ap.parse_args()
    args.workspace = args.workspace.resolve()
    args.patterns = build_files(args.workspace)
    needs = dict(NEEDS)
    if HINTS_CHOICE in (args.workspace / R8Q / "device.mk").read_text().splitlines():
        VENDOR.append(HINTS_POLICY)
        needs |= HINTS_NEEDS
    args.flags = re.findall(r'"(RELEASE_[A-Z0-9_]+)"', (args.workspace / SYSTEM / "flagging/Android.bp").read_text())
    if unknown := set(args.off) - set(args.flags):
        raise SystemExit(f"flag que a política não usa: {', '.join(sorted(unknown))}")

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
