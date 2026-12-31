#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mede uma opção ligada e desligada no mesmo aparelho e grava o CSV de tools/bench.py.

    tools/measure.py --alias r8q-a --ambient 24 --prop vendor.powerhal.r8q.launch --out medidas.csv
    tools/measure.py --alias r8q-a --ambient 24 --prop vendor.powerhal.r8q.interaction \\
        --scenario scroll --out medidas.csv
    tools/bench.py medidas.csv --base reference --candidate performance --goal app-start

Cenários:
  app-start  abertura a frio, do pedido ao primeiro quadro (TotalTime de am start -W)
  scroll     P95 e P99 do tempo de quadro ao rolar (gfxinfo framestats)

Alterna a ordem a cada par, espera a temperatura voltar ao ponto de partida e marca
como inválida a rodada com limitação térmica, troca de frequência da tela, abertura
que não foi a frio ou poucos quadros. Energia fica em branco: nenhum contador do r8q
foi validado contra um medidor.

Muda no aparelho só a propriedade pedida, que volta ao valor original no fim. Fecha e
abre o app escolhido e, em scroll, desliza o dedo na tela dele. As propriedades
vendor.* pedem shell root, que este script não ativa.
"""
import argparse
import csv
import math
import re
import sys
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import FIELDS, PAIR_START, good_alias  # noqa: E402
from collect_logs import Adb, confirm, pick  # noqa: E402

MIN_FRAMES = 200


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

    def set(self, name, value):
        try:
            self.shell(f"setprop {name} '{value}'")
        except Failed:
            pass  # o motivo útil é o de baixo
        if self.prop(name) != value:
            raise Failed(f"{name} não aceitou o valor {value!r}. Ela precisa de shell root: numa build userdebug, ligue "
                         "Depuração com root nas opções do desenvolvedor e rode adb root. Numa build user não há como.")


def build_sha(device, given):
    if given:
        return given
    name = device.prop("ro.build.version.incremental")
    found = re.search(r"r8q\.([0-9a-f]{12})(-modificado)?", name)
    if not found:
        raise Failed(f"a build se chama {name!r}, não foi feita por tools/build_rom.sh. Passe --build-sha.")
    if found.group(2):
        raise Failed("a build saiu de uma árvore com mudanças sem commit, não dá para dizer o que ela mede. Passe --build-sha se souber.")
    return found.group(1)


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


def cool(device, target, limit):
    stop = time.monotonic() + limit
    while True:
        now = device.temperature()
        if (target is None or now <= target + PAIR_START / 2) and not device.throttled():
            return now
        if time.monotonic() > stop:
            raise Failed(f"o aparelho não esfriou em {limit:.0f} s: está em {now:.1f} °C e partiu de {target if target is not None else now:.1f} °C.")
        time.sleep(min(10, limit / 10))


def measure(device, args, sha, write):
    scenario = {"app-start": app_start, "scroll": scroll}[args.scenario]
    original, start, bad = device.prop(args.prop), None, 0
    try:
        for run in range(args.first_run, args.first_run + args.pairs):
            order = [("reference", args.off), (args.candidate, args.on)]
            for profile, value in order if run % 2 else reversed(order):
                begin = cool(device, start, args.cool)
                start = begin if start is None else start
                device.set(args.prop, value)
                hz = device.refresh()
                values, why = scenario(device, args)
                end = device.temperature()
                if not why and device.throttled():
                    why = "limitação térmica"
                if not why and device.refresh() != hz:
                    why = "a frequência da tela mudou"
                bad += bool(why)
                print(f"par {run} {profile}: " + (why or ", ".join(f"{m} {v:.1f} {u}" for (m, u), v in values.items())))
                for (metric, unit), number in (values or {("nenhuma", "ms"): 0}).items():
                    write(dict(build_sha=sha, profile=profile, device_alias=args.alias, scenario=args.scenario, run=run, refresh_hz=hz,
                               ambient_c=args.ambient, start_temp_c=begin, end_temp_c=end, primary_metric=metric, unit=unit,
                               value=f"{number:.3f}", energy_mwh="", trace_id="", result="invalid" if why else "ok"))  # fmt: skip
    finally:
        device.run(["shell", f"setprop {args.prop} '{original}'"], 10)
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alias", required=True, help="apelido do aparelho, nunca o número de série")
    ap.add_argument("--ambient", type=float, required=True, help="temperatura do ambiente, em °C")
    ap.add_argument("--prop", required=True, help="propriedade que liga e desliga a opção")
    ap.add_argument("--on", default="true")
    ap.add_argument("--off", default="false")
    ap.add_argument("--candidate", default="performance", help="nome do perfil com a opção ligada")
    ap.add_argument("--scenario", choices=["app-start", "scroll"], default="app-start")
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
    ap.add_argument("--serial")
    ap.add_argument("--yes", action="store_true", help="não pergunta antes de começar")
    args = ap.parse_args()
    # Estes valores entram em comandos no aparelho.
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", args.prop) or not re.fullmatch(r"[A-Za-z0-9_.]+/[A-Za-z0-9_.$]+", args.component):
        ap.error("propriedade ou componente com caractere inválido")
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
        with open(args.out, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, FIELDS)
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
