#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Colhe no r8q o perfil que o AutoFDO usa para otimizar o kernel (T4 de docs/THINLTO.md).

    tools/afdo.py check
    tools/afdo.py collect --alias r8q-a --scene cortina --seconds 60 --out ~/r8q-afdo \\
        --recorder "$ANDROID_NDK/simpleperf/bin/android/arm64/simpleperf"
    tools/afdo.py convert ~/r8q-afdo --vmlinux ~/.../privado/vmlinux --autofdo create_llvm_prof --out r8q.afdo

O AutoFDO precisa saber que desvios o kernel tomou. No Cortex-A55 e no A77 quem grava isso é o
rastreio de instruções da CPU (ETM), e ele pede uma build do grupo afdo-collect. Nada aqui muda o
kernel nem liga a otimização: o resultado é um arquivo para a próxima build. A ROM não traz o
simpleperf, então o --recorder leva o do NDK para o aparelho e o apaga no fim.

`check` diz se dá para colher e o que impede. Em aparelho de loja o fusível de depuração pode ter
desligado o ETM. Nesse caso a unidade não aparece, e não há perfil neste aparelho.

`collect` grava uma cena por vez. Use cenas diferentes das que vão medir o ganho: treinar e medir
com a mesma cena prova só que o compilador decorou. A gravação contém endereços do kernel e fica
fora do Git. `convert` junta as cenas e gera o perfil, com as ferramentas do Android e do projeto AutoFDO.
"""
import argparse
import gzip
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import inside_git  # noqa: E402
from bench import good_alias  # noqa: E402
from collect_logs import Adb, confirm, pick  # noqa: E402

REMOTE, RECORDER = "/data/local/tmp/r8q-afdo.data", "/data/local/tmp/r8q-simpleperf"
NEEDED = ("AUTOFDO_CLANG", "CORESIGHT", "CORESIGHT_LINK_AND_SINK_TMC", "CORESIGHT_SOURCE_ETM4X")
CPUS, PERIOD = 8, 500009


class Failed(Exception):
    pass


def shell(adb, command, timeout=30):
    code, out, late = adb.run(["shell", command], timeout)
    return (None if late else code), out.decode("utf-8", "replace").strip()


def state(adb):
    """[(o que, está bom, explicação)] do que a coleta precisa."""
    out = []
    code, text = shell(adb, "id -u")
    out.append(("shell root", text == "0", "" if text == "0" else "rode 'adb root' em uma build userdebug"))
    code, raw, _ = adb.run(["exec-out", "cat /proc/config.gz"], 30)
    try:
        config = gzip.decompress(raw).decode()
    except (OSError, EOFError):
        config = ""
    missing = [n for n in NEEDED if f"CONFIG_{n}=y" not in config]
    out.append(("kernel do grupo afdo-collect", not missing, "" if not missing else f"faltam {', '.join(missing)}. Compile com R8Q_GROUPS=afdo-collect"))
    code, text = shell(adb, "ls /sys/bus/event_source/devices/cs_etm/ 2>/dev/null | grep -c '^cpu[0-9]'")
    units = int(text) if text.isdigit() else 0
    out.append(("ETM nas oito CPUs", units == CPUS, "" if units == CPUS else f"{units} de {CPUS} responderam. Sem isso o fusível de depuração deve estar queimado, e não há perfil neste aparelho"))
    return out


def check(adb):
    rows = state(adb)
    for name, good, why in rows:
        print(f"{'OK   ' if good else 'FALTA'} {name}{': ' + why if why else ''}")
    return all(good for _, good, _ in rows)


def collect(args, adb):
    if not good_alias(args.alias) or not re.fullmatch(r"[a-z0-9-]{1,30}", args.scene):
        raise Failed("--alias e --scene levam só letras minúsculas, números e hífen, e o apelido não pode parecer um número de série")
    if not 5 <= args.seconds <= 300:
        raise Failed("--seconds vai de 5 a 300: o rastreio enche a memória depressa")
    if inside_git(args.out):
        raise Failed("a pasta fica dentro de um repositório Git. O arquivo tem endereços do kernel, use outra")
    target = args.out / f"{args.scene}.data"
    if target.exists():
        raise Failed(f"{target} já existe")
    if not check(adb):
        raise Failed("não dá para colher neste estado")
    if not args.recorder.is_file():
        raise Failed(f"{args.recorder} não existe. É o simpleperf de arm64 do NDK")
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        code, out, late = adb.run(["push", str(args.recorder), RECORDER], 120)
        if late or code or shell(adb, f"chmod 755 {RECORDER}")[0]:
            raise Failed(f"não copiei o simpleperf: {out.decode(errors='replace')[-200:]}")
        print(f"Faça a cena {args.scene} agora, por {args.seconds} s")
        code, text = shell(adb, f"{RECORDER} record -e cs-etm:k -a --duration {args.seconds} -o {REMOTE}", args.seconds + 60)
        if code:
            raise Failed(f"simpleperf saiu com {code}: {text[-300:]}")
        lost = re.search(r"(\d+) lost|aux data loss|Samples lost: (\d+)", text)
        code, out, late = adb.run(["pull", REMOTE, str(target)], 300)
        if late or code or not target.is_file():
            raise Failed(f"não copiei a gravação: {out.decode(errors='replace')[-200:]}")
    finally:
        shell(adb, f"rm -f {REMOTE} {RECORDER}")
    _, release = shell(adb, "uname -r")
    (args.out / f"{args.scene}.json").write_text(json.dumps({"schema": 1, "device_alias": args.alias, "scene": args.scene, "seconds": args.seconds, "kernel": release,
                                                             "bytes": target.stat().st_size, "lost": bool(lost)}, indent=1) + "\n")  # fmt: skip
    print(f"{target}: {target.stat().st_size} bytes" + (". Houve perda de dados, repita com menos tempo" if lost else ""))


def convert(args):
    scenes = sorted(args.folder.glob("*.data"))
    if not scenes:
        raise Failed(f"não há gravação em {args.folder}")
    kernels = {json.loads(s.with_suffix(".json").read_text())["kernel"] for s in scenes}
    if len(kernels) != 1:
        raise Failed(f"as gravações são de kernels diferentes: {', '.join(sorted(kernels))}")
    if len(scenes) < 3:
        print(f"AVISO só {len(scenes)} cena(s). Um perfil de uma cena otimiza essa cena e pode piorar as outras")
    text, vmlinux = args.folder / "perfil.txt", args.vmlinux.resolve()
    if vmlinux.name != "vmlinux":
        raise Failed("--vmlinux tem que ser o vmlinux da mesma build, com os símbolos")
    steps = [[args.simpleperf, "inject", *(x for s in scenes for x in ("-i", str(s))), "-o", str(text), "--symdir", str(vmlinux.parent)],
             [args.autofdo, "--binary", str(vmlinux), "--profiler", "text", "--profile", str(text), "--format", "extbinary", "--out", str(args.out)]]  # fmt: skip
    for step in steps:
        print("$ " + " ".join(step))
        if subprocess.run(step, check=False).returncode:
            raise Failed(f"{step[0]} falhou")
    print(f"{args.out}: {args.out.stat().st_size} bytes. Para compilar com ele: TARGET_KERNEL_CLANG_AUTOFDO_PROFILE na ROM, ou CLANG_AUTOFDO_PROFILE no make do kernel")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "collect"):
        s = sub.add_parser(name)
        s.add_argument("--adb", default="adb")
        s.add_argument("--serial")
        s.add_argument("--yes", action="store_true")
        if name == "collect":
            s.add_argument("--alias", required=True)
            s.add_argument("--scene", required=True)
            s.add_argument("--seconds", type=int, default=60)
            s.add_argument("--out", type=Path, required=True)
            s.add_argument("--recorder", type=Path, required=True, help="simpleperf de arm64 do NDK")
    c = sub.add_parser("convert")
    c.add_argument("folder", type=Path)
    c.add_argument("--vmlinux", type=Path, required=True)
    c.add_argument("--simpleperf", default="simpleperf", help="o do host, em simpleperf/bin/linux/x86_64 do NDK")
    c.add_argument("--autofdo", default="create_llvm_prof")
    c.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    try:
        if args.cmd == "convert":
            convert(args)
            return 0
        adb = Adb(args.adb, pick(args.adb, args.serial)[0])
        confirm(adb, args.yes, "gravar o rastreio do kernel")
        if args.cmd == "check":
            return 0 if check(adb) else 1
        collect(args, adb)
        return 0
    except (Failed, OSError, ValueError, KeyError) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
