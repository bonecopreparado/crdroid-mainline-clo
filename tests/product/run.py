#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Resolve o produto lineage_r8q com o build/make do crDroid, sem baixar a ROM.

    tests/product/run.py DIR [--group G ...]

Baixa em DIR, nos commits de manifests/lock, só os makefiles e os arquivos que os
patches tocam. Aplica a série, compila o ckati e o release-config e pergunta ao
build/make o que a build vai usar, em user e userdebug. Depois monta cada build.prop
com o gerador do crDroid, que recusa propriedade repetida. Precisa de git, make, c++ e
Go, e leva cerca de um minuto na primeira vez.

Diferenças para a build: build/release vem do espelho do GrapheneOS, porque o original
fica em android.googlesource.com, e os perfis de AFDO ficam vazios. O Soong não roda:
módulo que falta ou nome repetido em Android.bp só aparece em `m nothing`.
"""

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import check_hals  # noqa: E402
import check_sepolicy  # noqa: E402
import kernel_config  # noqa: E402

SOURCES = json.loads((ROOT / "research/r8q-sources.json").read_text(encoding="utf-8"))
KATI = ("https://github.com/google/kati", "d8f8478383f90bfbf80c340f7f55183027697816")
RELEASE = ("https://github.com/GrapheneOS/platform_build_release", "ae3ffb8d0642486c4fa67d6ee3d93624de692373")
TREES = ["device/samsung/r8q", "device/mainline/common", "device/mainline/qcom-common"]
WHOLE = {"build/make", *TREES}
PARTIAL = {"build/soong": ["/scripts/", "/cmd/release_config/"], "vendor/lineage": [],
           "device/lineage/sepolicy": [], "frameworks/native": ["/build/"],
           "system/sepolicy": ["/flagging/"], "kernel/mainline/sm8250": ["/arch/arm64/boot/dts/qcom/sm8250.dtsi"],
           "vendor/samsung/r8q-firmware": ["/speaker/"]}  # fmt: skip

# O ganho analógico que o perfil original da Samsung usa nestes amplificadores com o firmware de proteção.
SPEAKER_GAIN = 18

# Nomes de pacote que são HAL, para achar algum que falte em research/hals.json.
HAL = re.compile(r"com\.android\.hardware\.(?!.*\.xml).*|.*hardware\..*[-.]service.*|vendor\.lineage\..*-service.*|org\.mainline\..*|mapper\..*|android\.system\.suspend.*")

# O release-config só usa uma função do Blueprint, que não publica módulo Go.
GO = {
    "blueprint/go.mod": "module github.com/google/blueprint\n\ngo 1.24\n",
    "blueprint/pathtools/pathtools.go": """package pathtools

import (
	"bytes"
	"os"
)

func WriteFileIfChanged(filename string, data []byte, perm os.FileMode) error {
	if old, err := os.ReadFile(filename); err == nil && bytes.Equal(old, data) {
		return nil
	}
	return os.WriteFile(filename, data, perm)
}
""",
    "go.mod": """module android/soong

go 1.24

require (
	github.com/google/blueprint v0.0.0
	google.golang.org/protobuf v1.36.12
)

replace github.com/google/blueprint => ./blueprint
""",
    "go.sum": """google.golang.org/protobuf v1.36.12 h1:pJOKDDOyeXErUroCihFAd5LQuwXBSpVnKGrj5o/fwxc=
google.golang.org/protobuf v1.36.12/go.mod h1:HTf+CrKn2C3g5S8VImy6tdcUvCska2kB7j23XfzDpco=
""",
}

PROPS = {"system": "System", "system_ext": "SystemExt", "product": "Product", "odm": "Odm", "vendor": "Vendor",
         "vendor_dlkm": "", "system_dlkm": "", "bootimage": ""}  # fmt: skip


def run(*command, **kw):
    r = subprocess.run([str(c) for c in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    if r.returncode:
        raise SystemExit(f"falhou: {' '.join(str(c) for c in command)}\n{r.stdout[-3000:]}")
    return r.stdout


def fetch(target, url, revision, patterns=None):
    """Traz um commit só, e do resto da árvore apenas os makefiles quando `patterns` não é None."""
    if (target / ".git/r8q-ok").exists():
        return
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    git = ["git", "-C", target]
    run(*git, "init", "-q")
    run(*git, "remote", "add", "origin", url)
    if patterns is not None:
        run(*git, "config", "core.sparseCheckout", "true")
        (target / ".git/info/sparse-checkout").write_text("\n".join(["*.mk", *patterns]) + "\n")
    run(*git, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", revision)
    run(*git, "checkout", "-q", "FETCH_HEAD")
    (target / ".git/r8q-ok").touch()


def locked():
    """Caminho -> (url, commit) no recorte."""
    root = ElementTree.parse(next((ROOT / "manifests/lock").glob("*.xml"))).getroot()
    remotes = {r.get("name"): r.get("fetch") for r in root.findall("remote")}
    default = root.find("default").get("remote")
    found = {}
    for p in root.findall("project"):
        base = remotes[p.get("remote") or default].replace("..", "https://github.com")
        found[p.get("path") or p.get("name")] = (f"{base.rstrip('/')}/{p.get('name')}", p.get("revision"))
    return found


def workspace(top, groups):
    ws, projects = top / "ws", locked()
    jobs = {a["path"]: [] for a in SOURCES["additions"]} | PARTIAL
    for p in json.loads((ROOT / "patches/series.json").read_text(encoding="utf-8"))["projects"]:
        text = "".join(f.read_text(encoding="utf-8", errors="replace") for f in (ROOT / "patches" / p["path"]).glob("*.patch"))
        jobs[p["path"]] = [*jobs.get(p["path"], []), *("/" + f for f in sorted(set(re.findall(r"^diff --git a/(\S+)", text, re.M))))]
    jobs |= dict.fromkeys(WHOLE)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        waiting = [pool.submit(fetch, ws / p, *projects[p], patterns) for p, patterns in jobs.items()]
        waiting += [pool.submit(fetch, ws / "build/release", *RELEASE), pool.submit(fetch, top / "kati", *KATI)]
        for w in waiting:
            w.result()
    for name in ("core", "target", "tools"):
        if not (ws / "build" / name).is_symlink():
            (ws / "build" / name).symlink_to(f"make/{name}")
    afdo = ws / "toolchain/pgo-profiles/sampling/afdo_profiles.mk"
    afdo.parent.mkdir(parents=True, exist_ok=True)
    afdo.write_text("# vazio: ver tests/product/run.py\n")
    patches = [sys.executable, "-B", ROOT / "tools/patches.py"]
    run(*patches, "revert", "--workspace", ws)
    print(run(*patches, "apply", "--workspace", ws, *(a for g in groups for a in ("--group", g))), end="")
    return ws


def build_tools(top, ws):
    jobs = os.cpu_count() or 1
    run("make", "-s", "-C", top / "kati", f"-j{jobs}", "ckati")
    module = top / "release-config"
    shutil.copytree(ws / "build/soong/cmd/release_config", module / "cmd/release_config", dirs_exist_ok=True)
    for name, text in GO.items():
        (module / name).parent.mkdir(parents=True, exist_ok=True)
        (module / name).write_text(text)
    run("go", "build", "-o", top / "bin/release-config", "./cmd/release_config/release_config", cwd=module)


def evaluate(top, ws, variant, names):
    """Os valores que get_build_var daria, e o soong.variables da build."""
    out = ws / f"out-{variant}"
    shutil.rmtree(out, ignore_errors=True)
    (out / ".module_paths").mkdir(parents=True)
    products = sorted(str(p.relative_to(ws)) for t in ("build/make/target/product", "vendor/lineage", *TREES) for p in (ws / t).rglob("AndroidProducts.mk"))
    (out / ".module_paths/AndroidProducts.mk.list").write_text("\n".join(products) + "\n")
    (out / "build_date.txt").write_text("1798675200\n")
    shutil.copy(top / "bin/release-config", out)
    env = {
        "PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "LC_ALL": "C", "SHELL": "/bin/bash", "TMPDIR": str(out),
        "PWD": str(ws), "TOP": str(ws), "OUT_DIR": out.name, "TARGET_PRODUCT": "lineage_r8q", "TARGET_RELEASE": SOURCES["rom"]["release_config"],
        "TARGET_BUILD_VARIANT": variant, "LINEAGE_BUILD": "r8q", "CALLED_FROM_SETUP": "true", "BUILD_SYSTEM": "build/make/core",
        "BUILD_NUMBER": "r8q.teste", "BUILD_DATETIME_FILE": str(out / "build_date.txt"), "WRITE_SOONG_VARIABLES": "true", "DUMP_MANY_VARS": " ".join(names),
    }  # fmt: skip
    text = run(top / "kati/ckati", "-f", "build/make/core/config.mk", "dump-many-vars", "MAKECMDGOALS=", cwd=ws, env=env)
    config = {}
    for part in ("variables", "extra.variables"):
        config |= json.loads((out / f"soong/soong.lineage_r8q.{part}").read_text())
    return dict(re.findall(r"^(\w+)='(.*?)'$", text, re.M | re.S)), config


def build_prop(ws, out, config, partition, extra=""):
    """Monta o build.prop de uma partição e devolve o erro do verificador da ROM."""
    folder = out / "props" / (partition + ("-controle" if extra else ""))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text(json.dumps(config))
    (folder / "extra.prop").write_text(extra)
    files = [ws / f for f in config.get(f"{PROPS[partition]}PropFiles") or []] + [folder / "extra.prop"]
    texts = {"build-hostname": "host", "build-number": "r8q.teste", "build-uuid": "0", "build-fingerprint": "f", "build-system-fingerprint": "f",
             "platform-preview-sdk-fingerprint": "REL", "date": "1798675200"}  # fmt: skip
    for name, text in texts.items():
        (folder / name).write_text(text + "\n")
    env = {**os.environ, "OUT_DIR": str(out), "PYTHONPATH": str(ws / "build/soong/scripts"), "PYTHONDONTWRITEBYTECODE": "1"}
    run(sys.executable, ws / "build/soong/scripts/gen_build_prop.py", *(f"--{n}-file={folder / n}" for n in texts), "--build-username=r8q",
        f"--product-config={folder / 'config.json'}", f"--partition={partition}", *(f"--prop-files={f}" for f in files), f"--out={folder / 'build.prop'}", env=env)  # fmt: skip
    r = subprocess.run([sys.executable, ws / "build/make/tools/post_process_props.py", "--sdk-version", str(config["Platform_sdk_version"]),
                        "--kernel-version-file-for-uffd-gc", "", folder / "build.prop"], env=env, capture_output=True, text=True)  # fmt: skip
    return r.stderr.strip() or ("erro sem mensagem" if r.returncode else "")


def missing_copies(ws, copies):
    """Origens de PRODUCT_COPY_FILES que não existem nos projetos baixados. O sparse checkout não atrapalha."""
    trees, lost = {}, []
    for source in (c.split(":")[0] for c in copies.split()):
        project = next((p for p in map(str, Path(source).parents) if (ws / p / ".git").is_dir()), None)
        if project:
            if project not in trees:
                trees[project] = set(run("git", "-C", ws / project, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
            if source[len(project) + 1 :] not in trees[project]:
                lost.append(source)
    return lost


def speaker_problems(dts, profile, copies):
    """O que impede os alto-falantes de tocar só pelo firmware que os protege."""
    now, problems = {}, set()
    for block in re.findall(r"EnableSequence \[(.*?)\]", profile, re.S):
        now |= dict(re.findall(r"name='((?:Left|Right) [^']+)' (\w+)", block))
        for side in ("Left", "Right"):
            if int(now[f"{side} Digital PCM Volume"]):
                if (now[f"{side} PCM Source"], now.get(f"{side} DSP1 Preload Switch")) != ("DSP", "1"):
                    problems.add(f"{side} toca sem o firmware")
                if int(now[f"{side} Analog PCM Volume"]) > SPEAKER_GAIN:
                    problems.add(f"{side} passa do ganho da Samsung")
    # Os nomes que o driver do amplificador e o q6routing pedem ao kernel.
    amps = re.findall(r'sound-name-prefix = "(Left|Right)";.*?cirrus,subsystem-id = "(\w+)";', dts, re.S)
    files = [f"cirrus/cs35l41-dsp1-spk-prot-{system}-{side.lower()}.{kind}" for side, system in amps for kind in ("wmfw", "bin")]
    files += re.findall(r'&q6routing {\s*firmware-name = "(.*?)";', dts)
    if len(files) != 5:
        problems.add(f"o DTS pede {len(files)} arquivos, e não 5")
    installed = {c.split(":")[1] for c in copies.split()}
    return sorted(problems) + [f"falta {f}" for f in files if f"vendor/firmware/{f}" not in installed]


def wrong_steps(ws, profile):
    """Clusters em que o perfil de consumo não lista os degraus de CPU que o DTS deixa. O Android os acha pela posição."""
    dts = ws / "kernel/mainline/sm8250/arch/arm64/boot/dts/qcom"
    soc, board = ((dts / f).read_text(encoding="utf-8") for f in ("sm8250.dtsi", "sm8250-samsung-r8q.dts"))
    wrong = []
    for cluster, cpu in enumerate((0, 4, 7)):
        speeds, powers = (re.findall(r"<value>(.*?)<", re.search(rf'cpu.{kind}.cluster{cluster}">(.*?)</array>', profile, re.S)[1]) for kind in ("core_speeds", "core_power"))
        table = re.search(rf"cpu{cpu}_opp_table: (.*?)\n\t}};", soc, re.S)[1]
        gone = re.search(rf"&cpu{cpu}_opp_table {{(.*?)\n}};", board, re.S)
        gone = re.findall(r"/delete-node/ opp-(\d+)000;", gone[1]) if gone else []
        # O DTS do SoC tem um degrau a mais, de outra versão do chip.
        offered = [f for f in re.findall(r"opp-(\d+)000 {", table) if f not in gone and int(f) <= int(speeds[-1])]
        if speeds != offered or len(powers) != len(speeds):
            wrong.append(f"cluster{cluster}")
    return wrong


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, metavar="DIR", help="pasta de trabalho")
    ap.add_argument("--group", action="append", default=[], help="grupo opcional de patches")
    args = ap.parse_args()
    top = args.folder.resolve()
    ws = workspace(top, args.group)
    build_tools(top, ws)

    limits = SOURCES["partitions"]
    want = {
        **SOURCES["expect"],
        "BOARD_BOOTIMAGE_PARTITION_SIZE": str(limits["boot"]), "BOARD_RECOVERYIMAGE_PARTITION_SIZE": str(limits["recovery"]),
        "BOARD_DTBOIMG_PARTITION_SIZE": str(limits["dtbo"]), "BOARD_SUPER_PARTITION_SIZE": str(limits["super"]),
        "TARGET_COPY_OUT_VENDOR": "vendor", "AB_OTA_UPDATER": "false", "TARGET_2ND_ARCH": "", "BOARD_INCLUDE_RECOVERY_DTBO": "true",
    }  # fmt: skip
    failed = 0

    def check(good, text, detail=""):
        nonlocal failed
        failed += not good
        print(f"{'OK   ' if good else 'FALHA'} {text}{'' if good or not detail else ': ' + detail}")

    sound = (ws / TREES[0] / "configs/audio/ucm2/Samsung/r8q/HiFi.conf").read_text(encoding="utf-8")
    dts = (ws / "kernel/mainline/sm8250/arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dts").read_text(encoding="utf-8")
    profile = (ws / TREES[0] / "overlays/overlay/frameworks/base/core/res/res/xml/power_profile.xml").read_text(encoding="utf-8")
    wrong = wrong_steps(ws, profile)
    check(not wrong, "o perfil de consumo tem os degraus de CPU que o DTS deixa", ", ".join(wrong))
    check(wrong_steps(ws, profile.replace("<value>614400<", "<value>518400</value><value>614400<")) == ["cluster0"], "controle: um degrau a mais é recusado")

    # O que os conferidores anotam à mão sobre o produto tem que ser o que ele resolve.
    annotated = check_sepolicy.product_values(ws, None)
    fragments = "TARGET_KERNEL_CONFIG_EXT"
    known = {p for r in check_hals.load(args.group)["hals"] for p in r["packages"]}
    names = [*want, *annotated, fragments, "PRODUCT_PACKAGES", "PRODUCT_COPY_FILES", "BOARD_KERNEL_CMDLINE", "TARGET_BUILD_VARIANT"]
    for variant in ("user", "userdebug"):
        print(f"== {variant}")
        values, config = evaluate(top, ws, variant, names)
        for name, value in {**want, "TARGET_BUILD_VARIANT": variant}.items():
            check(values.get(name) == value, f"{name}={values.get(name)}", f"esperado {value}")
        size = len(values["BOARD_KERNEL_CMDLINE"])
        check(size < 512, f"a cmdline tem {size} caracteres, menos de 512")
        used = (ROOT / "research" / "cmdline.txt").read_text().split()
        check(values["BOARD_KERNEL_CMDLINE"].split() == used, "a cmdline é a de research/cmdline.txt, que os testes em VM usam")
        lost = missing_copies(ws, values["PRODUCT_COPY_FILES"])
        check(not lost, "os arquivos copiados existem", ", ".join(lost[:5]))
        copies = values["PRODUCT_COPY_FILES"]
        wrong = speaker_problems(dts, sound, copies)
        check(not wrong, "os alto-falantes só tocam pelo firmware que os protege, e ele está na imagem", ", ".join(wrong))
        controls = [(sound.replace("'Left PCM Source' DSP", "'Left PCM Source' ASP"), copies), (sound, copies.replace("r8q-right.wmfw", "r8q.wmfw"))]
        check(all(speaker_problems(dts, *c) for c in controls), "controle: tocar por fora do firmware ou sem um arquivo é recusado")
        packages = set(values["PRODUCT_PACKAGES"].split())
        differ = sorted(known - packages) + sorted(p for p in packages - known if HAL.fullmatch(p))
        check(not differ, "research/hals.json tem os HALs do produto, sem faltar nem sobrar", ", ".join(differ))
        errors = {p: build_prop(ws, ws / f"out-{variant}", config, p) for p in PROPS}
        check(not any(errors.values()), "nenhum build.prop repete propriedade", "; ".join(f"{p}: {e}" for p, e in errors.items() if e))
        blur = re.findall(r"^ro\.surface_flinger\.supports_background_blur=(.*)$", (ws / f"out-{variant}/props/vendor/build.prop").read_text(), re.M)
        check(blur == [str(int("blur" in args.group))], f"o desfoque sai {'ligado' if 'blur' in args.group else 'desligado'}", str(blur))
        twice = build_prop(ws, ws / f"out-{variant}", config, "vendor", "ro.surface_flinger.set_idle_timer_ms=2000\n")
        check("duplicate" in twice, "controle: uma propriedade repetida é recusada", twice)
        differ = [n for n, v in annotated.items() if values[n].split() != ([] if v == "false" else v.split())]
        check(not differ, "check_sepolicy.py anota as pastas e as flags certas", ", ".join(differ))
        order = [f.replace("$(DEVICE_PATH)", TREES[0]) for f in kernel_config.board_fragments(ws / TREES[0])[1]]
        check(values[fragments].split() == order, "kernel_config.py junta os mesmos fragmentos, na mesma ordem", values[fragments])
    print(f"\n{'REPROVADO' if failed else 'APROVADO'}: {failed} falha(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
