#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Coleta logs de um r8q pelo ADB, só com leitura, e mascara antes de gravar.

    tools/collect_logs.py --out logs               # aparelho ligado ou no recovery
    tools/collect_logs.py --out logs --follow 180  # liga o aparelho durante a coleta
    tools/collect_logs.py --list                   # mostra os comandos e sai

Não usa root, não muda propriedade, política nem partição, e não envia nada. O
que o Android negar fica registrado como negado. Os arquivos ficam só nesta
máquina: leia antes de enviar.
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from redact import Redactor  # noqa: E402

# (nome, comando no aparelho, segundos, também no recovery)
COMMANDS = [
    ("getprop", "getprop", 15, True),
    ("versao", "uname -a; cat /proc/version", 10, True),
    ("cmdline", "cat /proc/cmdline; echo; cat /proc/bootconfig", 10, True),
    ("dmesg", "dmesg", 20, True),
    ("pstore", "for f in /sys/fs/pstore/*; do echo \"== $f\"; cat \"$f\"; done", 20, True),
    ("motivo-do-boot", "getprop ro.boot.bootreason; getprop sys.boot.reason; getprop sys.boot.reason.last; getprop persist.sys.boot.reason.history", 10, False),
    ("logcat", "logcat -b main,system,crash,events,kernel -v threadtime -v monotonic -d", 60, False),
    ("logcat-anterior", "logcat -L -b main,system,crash -v threadtime -v monotonic -d", 60, False),
    ("particoes", "ls -l /dev/block/by-name; cat /proc/partitions", 10, True),
    ("montagens", "cat /proc/mounts; df -h", 10, True),
    ("modulos", "cat /proc/modules", 10, True),
    ("kernel-config", "zcat /proc/config.gz", 15, True),
    ("selinux", "getenforce; ls -Z /sys/fs/bpf /sys/fs/bpf/net_shared", 10, False),
    ("servicos", "service list; lshal --types=b,p -i", 30, False),
    ("init", "getprop | grep init.svc", 15, False),
    ("deferred", "cat /sys/kernel/debug/devices_deferred", 10, True),
    ("memoria", "cat /proc/meminfo /proc/pressure/memory /proc/swaps; cat /sys/block/zram0/comp_algorithm /sys/block/zram0/mm_stat", 10, True),
    ("termico", "for z in /sys/class/thermal/thermal_zone*; do echo \"$(cat $z/type) $(cat $z/temp)\"; done", 15, True),
    ("gpu", "for f in /sys/class/devfreq/*gpu*/*; do [ -f \"$f\" ] && echo \"$f: $(cat \"$f\" 2>&1)\"; done", 10, False),
    ("suspensao", "cat /sys/power/suspend_stats/success /sys/power/suspend_stats/fail /sys/power/suspend_stats/last_failed_dev; dumpsys suspend_control_internal", 15, False),
    ("remoteproc", "for r in /sys/class/remoteproc/*; do echo \"$(cat $r/name): $(cat $r/state)\"; done", 10, False),
    ("video", "for v in /sys/class/video4linux/*; do echo \"$v: $(cat $v/name)\"; done", 10, False),
    ("usb", "cat /sys/class/udc/*/state; getprop sys.usb.config; getprop sys.usb.state", 10, True),
]  # fmt: skip
FOLLOW = [
    ("dmesg-ao-vivo", ["shell", "dmesg -w"]),
    ("logcat-ao-vivo", ["logcat", "-b", "all", "-v", "threadtime", "-v", "monotonic"]),
]
WRITES = re.compile(
    r"(^|[;|&(]\s*)(su|setprop|setenforce|dd|mount|umount|rm|mv|cp|chmod|chown|reboot|settings|pm|am|cmd|svc|mke2fs|insmod|rmmod|modprobe|tee|resetprop|root|remount)\b"
    r"|(?<![0-9&])>(?!&)")
MODELS = re.compile(r"^SM-G78(0G|1[A-Z0-9]*)$")


class Adb:
    def __init__(self, binary, serial):
        self.base = [binary, *(["-s", serial] if serial else [])]

    def run(self, args, timeout):
        """Devolve (código, saída, estourou o tempo)."""
        try:
            r = subprocess.run([*self.base, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
            return r.returncode, r.stdout, False
        except subprocess.TimeoutExpired as e:
            return None, e.stdout or b"", True

    def prop(self, name):
        code, out, _ = self.run(["shell", f"getprop {name}"], 10)
        return out.decode("utf-8", "replace").strip() if code == 0 else ""


def devices(binary):
    r = subprocess.run([binary, "devices"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    rows = [line.split() for line in r.stdout.decode("utf-8", "replace").splitlines()[1:] if line.strip()]
    return [(row[0], row[1]) for row in rows if len(row) >= 2]


def pick(binary, serial):
    found = devices(binary)
    if serial:
        found = [d for d in found if d[0] == serial]
    if not found:
        raise SystemExit("Nenhum aparelho no ADB. Confira o cabo e a autorização na tela.")
    if len(found) > 1:
        raise SystemExit(f"Há {len(found)} aparelhos ligados. Deixe só o r8q ou passe --serial.")
    if found[0][1] not in ("device", "recovery"):
        raise SystemExit(f"O aparelho está como {found[0][1]}. Autorize o ADB na tela e tente de novo.")
    return found[0]


def confirm(adb, assume, verb="coletar"):
    device = adb.prop("ro.product.device") or adb.prop("ro.product.vendor.device")
    model = adb.prop("ro.boot.em.model") or adb.prop("ro.product.vendor.model") or adb.prop("ro.product.model")
    hardware = adb.prop("ro.hardware") or adb.prop("ro.boot.hardware")
    if device == "r8s" or "exynos" in hardware.lower():
        raise SystemExit("Este é o r8s, com Exynos. Este port não serve para ele.")
    if device != "r8q":
        raise SystemExit(f"O aparelho se identifica como {device or 'desconhecido'}, não como r8q. Nada foi feito.")
    print(f"Aparelho: {device}, modelo {model or 'não informado'}")
    if not MODELS.match(model):
        print("AVISO o modelo não é SM-G780G nem SM-G781. Confira a variante antes de comparar resultados.")
    if not assume and input(f"Digite r8q para {verb} neste aparelho: ").strip() != "r8q":
        raise SystemExit("Cancelado, nada foi feito.")
    return model


def follow(adb, seconds, redactor, out, started):
    """Grava dmesg e logcat enquanto o aparelho liga. Reabre se a conexão cair."""
    stop, buffers = time.monotonic() + seconds, {name: [] for name, _ in FOLLOW}

    def pump(name, args):
        while time.monotonic() < stop:
            process = subprocess.Popen([*adb.base, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            timer = threading.Timer(max(0.1, stop - time.monotonic()), process.kill)
            timer.start()
            for raw in process.stdout:
                buffers[name].append(f"{time.monotonic() - started:10.3f} {raw.decode('utf-8', 'replace')}")
            process.wait()
            timer.cancel()
            if time.monotonic() < stop:
                buffers[name].append(f"{time.monotonic() - started:10.3f} == conexão perdida, tentando de novo\n")
                time.sleep(1)

    threads = [threading.Thread(target=pump, args=item) for item in FOLLOW]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for name, lines in buffers.items():
        (out / f"{name}.txt").write_text(redactor.text("".join(lines)), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("logs"))
    ap.add_argument("--alias", default="r8q-a", help="apelido do aparelho nos arquivos, sem número de série")
    ap.add_argument("--serial", help="escolhe o aparelho; não é gravado")
    ap.add_argument("--follow", type=int, default=0, metavar="S", help="acompanha dmesg e logcat por S segundos antes do resto")
    ap.add_argument("--yes", action="store_true", help="não pergunta; a identidade do aparelho ainda é conferida")
    ap.add_argument("--adb", default="adb")
    ap.add_argument("--list", action="store_true", help="mostra os comandos e sai")
    args = ap.parse_args()
    if args.list:
        for name, command, timeout, recovery in COMMANDS:
            print(f"{name:16} {timeout:3} s{'  recovery' if recovery else '          '}  {command}")
        return 0
    if not re.fullmatch(r"[a-z0-9-]{1,20}", args.alias) or re.fullmatch(r"r[a-z0-9]{10}", args.alias):
        ap.error("--alias: use letras minúsculas, números e hífen, e nunca o número de série")
    try:
        serial, state = pick(args.adb, args.serial)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SystemExit(f"Não consegui usar o adb: {e}")
    adb = Adb(args.adb, serial)
    model = confirm(adb, args.yes)
    known = [serial, *(adb.prop(p) for p in ("ro.serialno", "ro.boot.serialno", "ro.boot.em.did", "ro.boot.ap_serial", "ro.vendor.bt.bdaddr"))]
    redactor, started = Redactor(known), time.monotonic()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.out / f"{stamp}-{args.alias}"
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    if args.follow:
        print(f"Acompanhando por {args.follow} s")
        follow(adb, args.follow, redactor, out, started)
    for name, command, timeout, recovery in COMMANDS:
        if state == "recovery" and not recovery:
            continue
        begin = time.monotonic()
        code, raw, expired = adb.run(["shell", command], timeout)
        text = redactor.text(raw.decode("utf-8", "replace"))
        (out / f"{name}.txt").write_text(text, encoding="utf-8")
        denied = bool(re.search(r"(?i)permission denied|operation not permitted", text))
        status = "tempo esgotado" if expired else "negado em parte" if denied else "ok" if code == 0 else f"código {code}"
        rows.append({"arquivo": f"{name}.txt", "comando": command, "resultado": status, "bytes": len(text.encode()),
                     "inicio_monotonico_s": round(begin - started, 3), "duracao_s": round(time.monotonic() - begin, 3)})  # fmt: skip
        print(f"{status:16} {name}")
    summary = {
        "schema": 1, "coletado_em_utc": stamp, "aparelho": args.alias, "modelo": redactor.text(model), "estado": state,
        "uptime_s": (adb.run(["shell", "cat /proc/uptime"], 10)[1].decode("utf-8", "replace").split() or [""])[0],
        "fim_monotonico_s": round(time.monotonic() - started, 3), "mascarados": redactor.counts, "arquivos": rows,
    }  # fmt: skip
    (out / "resumo.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nPronto: {out}. Mascarados: {sum(redactor.counts.values())} valores.")
    print("Leia os arquivos antes de enviar. O filtro não reconhece tudo, por exemplo nomes de pessoas e de redes no meio de uma frase.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
