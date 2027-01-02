#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mede uma opção ligada e desligada no mesmo aparelho e grava o CSV de tools/bench.py.

    tools/measure.py --alias r8q-a --ambient 24 --prop vendor.powerhal.r8q.launch --out medidas.csv
    tools/measure.py --alias r8q-a --ambient 24 --prop vendor.powerhal.r8q.interaction \\
        --scenario scroll --out medidas.csv
    tools/measure.py --alias r8q-a --ambient 24 --option gpu-load-limit --scenario shade --out medidas.csv
    tools/bench.py medidas.csv --base reference --candidate performance --goal app-start

Cenários:
  app-start  abertura a frio, do pedido ao primeiro quadro (TotalTime de am start -W)
  scroll     P95 e P99 do tempo de quadro ao rolar (gfxinfo framestats)
  shade      quadros que o SurfaceFlinger perde ao abrir e fechar a cortina de notificações
  disk       leitura de 4 KiB, fsync, e a mesma leitura com outra gravação em andamento.
             Vira disk-read, disk-fsync, disk-busy e disk-busy-write no CSV. Usa um arquivo
             de 256 MiB em /data/local/tmp, apagado no fim, e grava alguns GB por rodada

Opções do sistema (--option), com o valor ligado e o desligado:
  gpu-load-limit  50 e 100: piso de carga da GPU, ou só a decisão do TrustZone
  gpu-bw-boost    1 e 0: mais banda para a GPU saturada. Pede o grupo gpu-bandwidth
  cpu-rampup      16000 e 0: a frequência sobe mais cedo na CPU ocupada. Pede o grupo cpu-rampup
  cpu-shares      51 e 1024: 5% ou peso igual para os grupos de trabalho de fundo. Vale em
                  qualquer build, mas olhe o pior quadro: sem o grupo sched-proxy, 51 pode
                  travar a interface por 200 ms em um mutex do kernel
  cpu-pelt        2 e 1: meia-vida de 16 ms na medida de carga. Pede o grupo sched-pelt
  preempt         lazy e full: uma thread normal só sai da CPU ao voltar do kernel. Vale em
                  qualquer build userdebug
  sched-bore      1 e 0: penalidade do BORE. Pede o grupo sched-bore. Desligado não é o EEVDF puro
  io-scheduler    kyber e mq-deadline, no sda
  window-blur     0 e 1 em disable_window_blurs: o desfoque atrás das janelas. Pede uma
                  build com o grupo blur

Com --aa, os dois lados usam o valor desligado e viram reference e reference-aa. É o ruído da
própria medida, e tools/bench.py o desconta com --aa reference-aa. Use rodadas com outros
números, por exemplo --first-run 101.

Alterna a ordem a cada par, espera a temperatura voltar ao ponto de partida e marca
como inválida a rodada com limitação térmica, troca de frequência da tela, abertura
que não foi a frio ou poucos quadros. Energia fica em branco: nenhum contador do r8q
foi validado contra um medidor.

Muda no aparelho só a opção pedida, que volta ao valor original no fim. Fecha e abre o
app escolhido. Em scroll, desliza o dedo na tela dele. Em shade, zera a contagem de
quadros do SurfaceFlinger. Fora o window-blur, tudo pede shell root, que este script
não ativa. O disk compila tools/disk_probe.c com gcc-aarch64-linux-gnu.
"""
import argparse
import csv
import math
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import EXTRA, FIELDS, PAIR_START, good_alias  # noqa: E402
from collect_logs import Adb, confirm, pick  # noqa: E402

MIN_FRAMES = 200
PROBE = "/data/local/tmp/r8q-disk-probe"
HAS_BLUR = "ro.surface_flinger.supports_background_blur"
# Só estas. Um caminho livre deixaria gravar em tensão, carga e temperatura.
# As que o coletor de sessões longas também muda estão em tools/soc_sampler.c, com os mesmos caminhos.
SHARES = " ".join(f"/dev/cpuctl/{group}/cpu.shares" for group in ("background", "system-background", "dex2oat"))
RAMPUP = " ".join(f"/sys/devices/system/cpu/cpufreq/policy{n}/schedutil/rampup_us" for n in (0, 4, 7))
OPTIONS = {
    "gpu-load-limit": ("/sys/module/governor_adreno_tz/parameters/busy_percent_max", "50", "100"),
    "gpu-bw-boost": ("/sys/module/msm/parameters/bw_boost", "1", "0"),
    "cpu-rampup": (RAMPUP, "16000", "0"),
    "cpu-shares": (SHARES, "51", "1024"),
    "cpu-pelt": ("/proc/sys/kernel/sched_pelt_multiplier", "2", "1"),
    "preempt": ("/sys/kernel/debug/sched/preempt", "lazy", "full"),
    "sched-bore": ("/proc/sys/kernel/sched_bore", "1", "0"),
    "io-scheduler": ("/sys/block/sda/queue/scheduler", "kyber", "mq-deadline"),
    "window-blur": ("disable_window_blurs", "0", "1"),
}


class Failed(Exception):
    pass


class Device(Adb):
    def shell(self, command, timeout=30):
        code, out, late = self.run(["shell", command], timeout)
        if late or code != 0:
            raise Failed(f"{command}: {'estourou o tempo' if late else out.decode('utf-8', 'replace').strip()[:200]}")
        return out.decode("utf-8", "replace")

    def find(self, command, pattern):
        found = re.search(pattern, self.shell(command))
        if not found:
            raise Failed(f"não achei {pattern!r} em {command!r}. O formato da saída mudou.")
        return found.group(1)

    def temperature(self):
        return int(self.find("dumpsys battery", r"temperature: (-?\d+)")) / 10

    def throttled(self):
        return int(self.find("dumpsys thermalservice", r"Thermal Status: (\d+)")) > 0

    def refresh(self):
        return round(float(self.find("dumpsys display", r"renderFrameRate (\d+(?:\.\d+)?)")))

    def get(self, name):
        if name not in OPTIONS:
            return self.prop(name)
        place = OPTIONS[name][0]
        text = self.shell(f"cat {place}" if place.startswith("/") else f"settings get global {place}").strip()
        chosen = re.search(r"[\[(]([\w-]+)[\])]", text)  # alguns listam todos: none [mq-deadline] kyber, ou (full) lazy
        if chosen:
            return chosen.group(1)
        values = {{"Y": "1", "N": "0"}.get(v, v) for v in text.split("\n")}  # o kernel mostra 1 e 0 como Y e N
        if len(values) > 1:
            raise Failed(f"{name} está diferente entre os núcleos: {', '.join(sorted(values))}. Reinicie o aparelho.")
        return values.pop()

    def write(self, name, value, timeout=30):
        place = OPTIONS[name][0] if name in OPTIONS else ""
        if place.startswith("/"):
            command = " && ".join(f"echo {value} > {p}" for p in place.split())
        elif place:
            command = f"settings delete global {place}" if value == "null" else f"settings put global {place} {value}"
        else:
            command = f"setprop {name} '{value}'"
        return self.run(["shell", command], timeout)

    def set(self, name, value):
        self.write(name, value)
        if self.get(name) != value:
            raise Failed(f"{name} não aceitou o valor {value!r}. Ela precisa de shell root: numa build userdebug, ligue "
                         "Depuração com root nas opções do desenvolvedor e rode adb root. Numa build user não há como.")


def build_sha(device, given):
    if given:
        return given
    name = device.prop("ro.build.version.incremental")
    # Commit do repositório e identidade do conjunto de patches: dois perfis do mesmo commit são builds diferentes.
    found = re.search(r"r8q\.([0-9a-f]{12})(?:\.([0-9a-f]{12}))?(-modificado)?", name)
    if not found:
        raise Failed(f"a build se chama {name!r}, não foi feita por tools/build_rom.sh. Passe --build-sha.")
    if found.group(3):
        raise Failed("a build saiu de uma árvore com mudanças sem commit, não dá para dizer o que ela mede. Passe --build-sha se souber.")
    return found.group(1) + (found.group(2) or "")


def app_start(device, args):
    """Mediana das aberturas a frio, em ms."""
    package, times = args.component.split("/")[0], []
    for n in range(args.repeat + 1):  # a primeira aquece o cache de arquivos e não conta
        device.shell(f"am force-stop {package}")
        time.sleep(args.settle)
        out = device.shell(f"am start -W -n {args.component}", 60)
        state, total = re.search(r"LaunchState: (\w+)", out), re.search(r"TotalTime: (\d+)", out)
        if not total or "Status: ok" not in out:
            raise Failed("am start não abriu o app: " + " ".join(out.split())[:200])
        if state and state.group(1) != "COLD":
            return {}, f"abertura {state.group(1)}, não a frio"
        if n:
            times.append(int(total.group(1)))
        time.sleep(args.settle)
    return {("ttid", "ms"): median(times)}, ""


def frames(text):
    """Duração de cada quadro válido, em ms, pela chave IntendedVsync."""
    out, header = {}, None
    for line in text.splitlines():
        cells = line.strip().rstrip(",").split(",")
        if cells[0] == "---PROFILEDATA---":
            header = None
        elif cells[0] == "Flags":
            header = cells
        elif header and len(cells) == len(header) and cells[0] == "0":
            row = dict(zip(header, map(int, cells)))
            out[row["IntendedVsync"]] = (row["FrameCompleted"] - row["IntendedVsync"]) / 1e6
    return out


def percentile(values, p):
    values = sorted(values)
    return values[max(0, math.ceil(p / 100 * len(values)) - 1)]


def scroll(device, args):
    package, seen = args.component.split("/")[0], {}
    device.shell(f"am force-stop {package}")
    device.shell(f"am start -W -n {args.component}", 60)
    time.sleep(args.settle * 2)
    device.shell(f"dumpsys gfxinfo {package} reset")
    for n in range(args.repeat * 4):
        ends = ("1700", "600") if n % 4 < 2 else ("600", "1700")
        device.shell(f"input swipe 540 {ends[0]} 540 {ends[1]} 120")
        time.sleep(args.settle)
        seen.update(frames(device.shell(f"dumpsys gfxinfo {package} framestats")))
    if len(seen) < args.min_frames:
        return {}, f"só {len(seen)} quadros, são precisos {args.min_frames}"
    return {("frame-p95", "ms"): percentile(seen.values(), 95), ("frame-p99", "ms"): percentile(seen.values(), 99)}, ""


def shade(device, args):
    device.shell(f"am start -W -n {args.component}", 60)
    time.sleep(args.settle * 2)
    device.shell("dumpsys SurfaceFlinger --timestats -clear")
    for _ in range(args.repeat * 4):
        for move in ("expand-notifications", "collapse"):
            device.shell(f"cmd statusbar {move}")
            time.sleep(args.settle)
    out = device.shell("dumpsys SurfaceFlinger --timestats -dump -maxlayers 0")
    total, missed = (re.search(rf"^{name} = (\d+)", out, re.M) for name in ("totalFrames", "missedFrames"))
    if not total or not missed:
        raise Failed("o SurfaceFlinger não devolveu a contagem de quadros. O formato da saída mudou.")
    total, missed = int(total.group(1)), int(missed.group(1))
    if total < args.min_frames:
        return {}, f"só {total} quadros, são precisos {args.min_frames}"
    return {("missed-frames", "jank_pct"): 100 * missed / total}, ""


def disk(device, args):
    with tempfile.TemporaryDirectory(prefix="r8q-disk-") as tmp:
        built = Path(tmp) / "probe"
        try:
            subprocess.run([args.cc, "-static", "-O2", "-pthread", "-o", built, Path(__file__).with_name("disk_probe.c")], check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            raise Failed(f"não compilei o disk_probe.c: {e}") from e
        code, out, _ = device.run(["push", str(built), PROBE], 60)
    if code != 0:
        raise Failed("adb push: " + out.decode("utf-8", "replace").strip()[:200])
    try:
        out = device.shell(f"chmod 755 {PROBE} && {PROBE} {PROBE}.dat 256 2", 120)
    finally:
        device.run(["shell", f"rm -f {PROBE} {PROBE}.dat"], 30)
    rows = [line.split() for line in out.splitlines()]
    return {(metric, unit, scenario): float(value) for scenario, metric, unit, value in rows}, ""


def conditions(device, component):
    """O que tem que ser igual nos dois lados de um par, para tools/bench.py conferir."""
    package, battery = component.split("/")[0], device.shell("dumpsys battery")
    version = re.search(r"versionName=(\S+)", device.shell(f"dumpsys package {package}"))
    sizes = re.findall(r"size: (\d+x\d+)", device.shell("wm size"))
    level = re.search(r"level: (\d+)", battery)
    return {
        "app_version": re.sub(r"[^\w.+-]", "_", version.group(1)) if version else "",
        "resolution": sizes[-1] if sizes else "",  # a última é a que está em uso
        "brightness": device.shell("settings get system screen_brightness").strip(),
        "power_source": "+".join(re.findall(r"(AC|USB|Wireless|Dock) powered: true", battery)).lower() or "bateria",
        "battery_pct": level.group(1) if level else "",
    }


def cool(device, target, limit):
    stop = time.monotonic() + limit
    while True:
        now = device.temperature()
        if (target is None or now <= target + PAIR_START / 2) and not device.throttled():
            return now
        if time.monotonic() > stop:
            raise Failed(f"o aparelho não esfriou em {limit:.0f} s: está em {now:.1f} °C e partiu de {target if target is not None else now:.1f} °C.")
        time.sleep(min(10, limit / 10))


SCENARIOS = {"app-start": app_start, "scroll": scroll, "shade": shade, "disk": disk}


def measure(device, args, sha, write):
    scenario = SCENARIOS[args.scenario]
    # Sem suporte, os dois lados seriam iguais e o desfoque pareceria não custar nada.
    if args.option == "window-blur" and device.shell(f"getprop {HAS_BLUR}").strip() != "1":
        raise Failed("esta build sai sem o desfoque. Compile com o grupo blur para medir.")
    original, start, bad = device.get(args.option), None, 0
    try:
        for run in range(args.first_run, args.first_run + args.pairs):
            order = [("reference", args.off), ("reference-aa", args.off) if args.aa else (args.candidate, args.on)]
            for position, (profile, value) in enumerate(order if run % 2 else reversed(order), 1):
                begin = cool(device, start, args.cool)
                start = begin if start is None else start
                device.set(args.option, value)
                hz, same = device.refresh(), conditions(device, args.component)
                values, why = scenario(device, args)
                end = device.temperature()
                if not why and device.throttled():
                    why = "limitação térmica"
                if not why and device.refresh() != hz:
                    why = "a frequência da tela mudou"
                bad += bool(why)
                print(f"par {run} {profile}: " + (why or ", ".join(f"{m} {v:.3g} {u}" for (m, u, *_), v in values.items())))
                for (metric, unit, *own), number in (values or {("nenhuma", "ms"): 0}).items():
                    write(dict(build_sha=sha, profile=profile, device_alias=args.alias, scenario=own[0] if own else args.scenario, run=run, refresh_hz=hz,
                               ambient_c=args.ambient, start_temp_c=begin, end_temp_c=end, primary_metric=metric, unit=unit,
                               value=f"{number:.3f}", energy_mwh="", trace_id="", result="invalid" if why else "ok",
                               position=position, cooling=args.cooling, **same))  # fmt: skip
    finally:
        device.write(args.option, original, 10)
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alias", required=True, help="apelido do aparelho, nunca o número de série")
    ap.add_argument("--ambient", type=float, required=True, help="temperatura do ambiente, em °C")
    option = ap.add_mutually_exclusive_group(required=True)
    option.add_argument("--prop", help="propriedade que liga e desliga a opção")
    option.add_argument("--option", choices=OPTIONS, help="opção do sistema, da lista acima")
    ap.add_argument("--on", help="padrão: true, ou o valor da lista acima")
    ap.add_argument("--off", help="padrão: false, ou o valor da lista acima")
    ap.add_argument("--aa", action="store_true", help="mede a referência contra ela mesma, para saber o ruído")
    ap.add_argument("--cooling", default="nenhuma", help="refrigeração externa, por exemplo ventoinha")
    ap.add_argument("--candidate", default="performance", help="nome do perfil com a opção ligada")
    ap.add_argument("--scenario", choices=SCENARIOS, default="app-start")
    ap.add_argument("--component", default="com.android.settings/.Settings")
    ap.add_argument("--pairs", type=int, default=5)
    ap.add_argument("--first-run", type=int, default=1, help="para continuar um CSV")
    ap.add_argument("--repeat", type=int, default=5, help="medidas por rodada")
    ap.add_argument("--min-frames", type=int, default=MIN_FRAMES)
    ap.add_argument("--settle", type=float, default=1.0, help="segundos entre ações")
    ap.add_argument("--cool", type=float, default=300, help="espera máxima para esfriar, em segundos")
    ap.add_argument("--build-sha")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--adb", default="adb")
    ap.add_argument("--cc", default="aarch64-linux-gnu-gcc", help="compilador do cenário disk")
    ap.add_argument("--serial")
    ap.add_argument("--yes", action="store_true", help="não pergunta antes de começar")
    args = ap.parse_args()
    _, on, off = OPTIONS.get(args.option, ("", "true", "false"))
    args.option = args.option or args.prop
    args.on, args.off = on if args.on is None else args.on, off if args.off is None else args.off
    # Estes valores entram em comandos no aparelho.
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", args.option) or not re.fullmatch(r"[A-Za-z0-9_.]+/[A-Za-z0-9_.$]+", args.component):
        ap.error("propriedade ou componente com caractere inválido")
    if not re.fullmatch(r"[a-z0-9-]{1,20}", args.cooling):
        ap.error("--cooling é uma palavra curta, como ventoinha")
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]*", v) for v in (args.on, args.off)) or args.on == args.off:
        ap.error("--on e --off têm de ser valores simples e diferentes")
    if not good_alias(args.alias):
        ap.error("o apelido parece um número de série. Use algo como r8q-a")
    if args.pairs < 1 or args.repeat < 1:
        ap.error("pares e repetições começam em 1")
    device = Device(args.adb, pick(args.adb, args.serial)[0])
    confirm(device, args.yes, "medir")
    try:
        sha = build_sha(device, args.build_sha)
        new = not args.out.exists()
        if not new and args.out.read_text(encoding="utf-8").split("\n")[0].strip() != ",".join(FIELDS + EXTRA):
            raise Failed(f"{args.out} foi criado por uma versão antiga, com outras colunas. Grave em outro arquivo.")
        with open(args.out, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, FIELDS + EXTRA)
            if new:
                writer.writeheader()

            def write(row):
                writer.writerow(row)
                f.flush()

            bad = measure(device, args, sha, write)
    except Failed as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2
    print(f"{args.out}: {args.pairs} pares, {bad} rodada(s) inválida(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
