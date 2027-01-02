#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mede uma sessão longa de jogo no r8q e monta o relatório dos pares.

    tools/bench_sustained.py run --alias r8q-a --profile reference --run 1 --position 1 \\
        --scenario sustained-jogo --component com.exemplo.jogo/.Main --ambient 24 --out ~/r8q-sessoes
    tools/bench_sustained.py report ~/r8q-sessoes --candidate extreme-sustained --out ~/r8q-relatorio

`run` grava uma sessão de 30 minutos. Quem lê o telefone é tools/soc_sampler.c, que fica rodando no
aparelho: depois de "pode tirar o cabo", meça na bateria. Ele guarda a curva inteira, com a
limitação térmica normal, e encerra a carga se a bateria passar de 45 °C, se CPU ou GPU passarem de
105 °C, se o Android declarar estado crítico ou se a leitura de temperatura sumir. Isso entra no
relatório como falha. As opções de --set voltam ao valor anterior mesmo com o cabo solto.

`report` junta as sessões, calcula as métricas e escreve relatorio.md, medidas.csv para o
tools/bench.py, series.csv e um gráfico por par. Só sai o que não identifica o aparelho.

Definições. Um quadro é um que chegou à tela, pelo instante real de exibição do SurfaceFlinger.
  FPS          quadros exibidos na janela ÷ duração da janela
  1% low       1000 ÷ média do 1% de intervalos mais longos, em ms
  engasgo      intervalo maior que 1,5 vez o intervalo típico da sessão
  pior janela  o menor FPS em 10 s seguidos
  até limitar  segundos até um dissipador do kernel ou o Android agir. Sem isso até o fim, o valor
               é um limite inferior (censored)
  GPU medida   ciclos do contador da própria GPU ÷ tempo, só com ela ligada. O relógio pedido não
               prova nada: quem programa o PLL é o firmware
A sessão é a unidade da comparação: milhares de quadros da mesma sessão não são testes independentes.

Energia e potência saem do medidor de bateria do telefone, que ninguém conferiu contra um externo.
Servem para comparar o mesmo aparelho com ele mesmo. Tudo aqui pede shell root, que este script não
ativa. Sem root, as colunas negadas ficam vazias e, sem temperatura, a sessão não começa.
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from bisect import bisect_left
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import inside_git  # noqa: E402
from bench import EXTRA, FIELDS, METRICS, good_alias  # noqa: E402
from collect_logs import confirm, pick  # noqa: E402
from measure import OPTIONS, Device, Failed, build_sha, conditions, cool, percentile  # noqa: E402

REMOTE = "/data/local/tmp/r8q-soc-sampler"
WARM, FIRST, LAST, STEP, WINDOW = 0, 60, 600, 10, 10
MIN_LONG = 1200  # abaixo de 20 minutos não há "dez minutos finais" separados do começo
COVERAGE = 0.95
# O driver da GPU e a IOMMU escrevem isto quando algo dá errado. Nada aqui identifica o aparelho.
GPU_ERRORS = r"hangcheck recover|GMU watchdog expired|GMU firmware fault|GMU AHB bus error|gpu fault: ttbr0|Unhandled context fault"


# ------------------------------------------------------------------ leitura


def parse(text):
    """Separa o que o coletor escreveu. Os instantes viram segundos desde a primeira amostra."""
    out = {"columns": [], "samples": [], "frames": [], "lost": [], "status": [], "options": [], "abort": "", "cost": None, "ended": False}
    for line in text.splitlines():
        kind, _, rest = line.partition(" ")
        if kind == "C":
            out["columns"] = rest.split()
        elif kind == "S":
            stamp, *values = rest.split()
            if len(values) == len(out["columns"]):
                out["samples"].append((int(stamp), [None if v == "-" else int(v) for v in values]))
        elif kind == "F":
            out["frames"].append(int(rest.split()[1]))
        elif kind == "G":
            out["lost"].append(tuple(map(int, rest.split())))
        elif kind == "T":
            out["status"].append(tuple(map(int, rest.split())))
        elif kind == "O":
            out["options"].append(rest.split())
        elif kind == "A":
            out["abort"] = rest.split(" ", 1)[1]
        elif kind == "R":
            out["cost"] = tuple(map(int, rest.split()))
        elif kind == "Z":
            out["ended"] = True
    if not out["samples"]:
        raise Failed("a coleta não tem nenhuma amostra")
    zero = out["samples"][0][0]
    out["samples"] = [((t - zero) / 1e9, v) for t, v in out["samples"]]
    out["frames"] = sorted({(t - zero) / 1e9 for t in out["frames"] if t >= zero})
    out["lost"] = [((a - zero) / 1e9, (b - zero) / 1e9) for a, b in out["lost"]]
    out["status"] = [((t - zero) / 1e9, n) for t, n in out["status"]]
    out["seconds"] = out["samples"][-1][0]
    return out


def column(data, name):
    """[(segundo, valor)] de uma coluna, sem as leituras negadas."""
    if name not in data["columns"]:
        return []
    i = data["columns"].index(name)
    return [(t, v[i]) for t, v in data["samples"] if v[i] is not None]


def hottest(data, prefix):
    """A zona mais quente de cada instante, em °C."""
    index = [i for i, n in enumerate(data["columns"]) if n.startswith(prefix)]
    return [(t, max(v[i] for i in index if v[i] is not None) / 1000) for t, v in data["samples"] if any(v[i] is not None for i in index)]


# ------------------------------------------------------------------ contas


def between(frames, begin, end):
    return bisect_left(frames, begin), bisect_left(frames, end)


def rate(frames, begin, end):
    first, last = between(frames, begin, end)
    return (last - first) / (end - begin)


def intervals(frames, begin, end):
    first, last = between(frames, begin, end)
    return [(b - a) * 1000 for a, b in zip(frames[first:last], frames[first + 1 : last])]


def low1(gaps):
    worst = sorted(gaps, reverse=True)[: max(1, math.ceil(len(gaps) / 100))]
    return 1000 * len(worst) / sum(worst)


def janks(gaps, typical):
    return 100 * sum(1 for g in gaps if g > 1.5 * typical) / len(gaps)


def worst_window(frames, begin, end):
    return min((rate(frames, t, t + WINDOW) for t in range(int(begin), int(end - WINDOW) + 1)), default=0)


def throttled_at(data):
    """Primeiro segundo em que alguém reduziu o relógio por calor, ou None."""
    times = [t for i, n in enumerate(data["columns"]) if n.startswith("cool_") for t, v in data["samples"] if v[i]]
    times += [t for t, n in data["status"] if n > 0]
    return min(times, default=None)


def energy_mwh(data):
    """Integral de corrente × tensão. O sinal da corrente muda entre medidores, então vale o módulo."""
    amps, volts = dict(column(data, "batt_ua")), dict(column(data, "batt_uv"))
    points = [(t, abs(amps[t]) * volts[t] / 1e9) for t in amps if t in volts]  # mW
    if len(points) < 2:
        return None
    return sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(points, points[1:])) / 3600


def metrics(data):
    """{métrica: (valor, resultado)}. As de quadro só saem se houver quadros."""
    end, frames, out = data["seconds"], data["frames"], {}
    gaps = intervals(frames, WARM, end)
    if len(gaps) > 100:
        typical, last = median(gaps), max(0, end - LAST)
        out = {"fps-avg": rate(frames, WARM, end), "fps-first": rate(frames, WARM, min(FIRST, end)), "low1": low1(gaps), "frame-p50": typical,
               "frame-p95": percentile(gaps, 95), "frame-p99": percentile(gaps, 99), "jank": janks(gaps, typical),
               "fps-worst-window": worst_window(frames, WARM, end)}  # fmt: skip
        tail = intervals(frames, last, end)
        if end >= MIN_LONG and len(tail) > 100:
            out.update({"fps-last10": rate(frames, last, end), "low1-last10": low1(tail), "frame-p99-last10": percentile(tail, 99),
                        "jank-last10": janks(tail, typical)})  # fmt: skip
    out = {k: (v, "ok") for k, v in out.items()}
    hot = throttled_at(data)
    out["time-to-throttle"] = (max(hot, 1), "ok") if hot is not None else (end, "censored")
    energy = energy_mwh(data)
    if energy:
        out["power-avg"] = (energy * 3600 / end, "ok")
    if data.get("gpu_errors") is not None:
        out["gpu-errors"] = (data["gpu_errors"], "ok")
    temperature = [v for _, v in hottest(data, "tz_")]
    if temperature:
        out["temp-max"] = (max(temperature), "ok")
    return out


def problem(data):
    """(resultado, motivo) da sessão. Falha é do aparelho. Inválida é da medida."""
    if data["abort"]:
        return ("invalid" if data["abort"] == "coleta interrompida" else "fail"), data["abort"]
    if not data["ended"]:
        return "fail", "o coletor não chegou ao fim: o aparelho travou, reiniciou ou desligou"
    if data.get("gpu_errors"):
        return "fail", f"{data['gpu_errors']} erro(s) da GPU no log do kernel"
    lost = sum(b - a for a, b in data["lost"])
    if data["frames"] and lost > (1 - COVERAGE) * data["seconds"]:
        return "invalid", f"a coleta perdeu quadros em {lost:.0f} s da sessão"
    return "ok", ""


def binned(data):
    """Uma linha a cada STEP segundos, só com números."""
    out, frames, end = [], data["frames"], data["seconds"]
    tracks = {"gpu_mhz": [(t, v / 1e6) for t, v in column(data, "gpu_cur")], "gpu_max_mhz": [(t, v / 1e6) for t, v in column(data, "gpu_max")],
              "gpu_real_mhz": [(t, v / 1e6) for t, v in column(data, "gpu_real")], "gpu_on_pct": column(data, "gpu_on"),
              "cpu7_mhz": [(t, v / 1e3) for t, v in column(data, "cpu7_hw") or column(data, "cpu7_req")],
              "cpu4_mhz": [(t, v / 1e3) for t, v in column(data, "cpu4_hw") or column(data, "cpu4_req")],
              "ddr_mb_s": [(t, v / 1e3) for t, v in column(data, "ddr_peak_kbps")],
              "gpu_c": hottest(data, "tz_gpu"), "cpu_c": hottest(data, "tz_cpu"), "batt_c": [(t, v / 10) for t, v in column(data, "batt_dc")]}  # fmt: skip
    for begin in range(0, max(1, int(end // STEP)) * STEP, STEP):
        gaps, row = intervals(frames, begin, begin + STEP), {"second": begin}
        row["fps"] = rate(frames, begin, begin + STEP) if frames else None
        row["frame_p99_ms"] = percentile(gaps, 99) if gaps else None
        for name, points in tracks.items():
            here = [v for t, v in points if begin <= t < begin + STEP]
            row[name] = sum(here) / len(here) if here else None
        out.append(row)
    return out


def residency(data, name, scale):
    """Parte do tempo em cada frequência, da maior para a menor, pelas amostras."""
    values = [v for _, v in column(data, name)]
    return [(f / scale, 100 * values.count(f) / len(values)) for f in sorted(set(values), reverse=True)] if values else []


# ------------------------------------------------------------------ sessão


def gpu_errors(device):
    """Linhas de erro no log do kernel, ou None se o log não abre."""
    code, out, late = device.run(["shell", "dmesg"], 30)
    return None if late or code != 0 else len(re.findall(GPU_ERRORS, out.decode("utf-8", "replace")))


def record(device, args, sha):
    package, out = args.component.split("/")[0], args.out / f"{args.scenario}-{args.run:03d}-{args.profile}"
    if out.exists():
        raise Failed(f"{out} já existe. Use outro --run.")
    same = conditions(device, args.component)
    level = int(same["battery_pct"] or 0)
    if level < args.min_battery:
        raise Failed(f"a bateria está em {level}%, a sessão pede {args.min_battery}% ou mais")
    with tempfile.TemporaryDirectory(prefix="r8q-sampler-") as tmp:
        built = Path(tmp) / "sampler"
        try:
            subprocess.run([args.cc, "-static", "-O2", "-o", built, Path(__file__).with_name("soc_sampler.c")], check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            raise Failed(f"não compilei o soc_sampler.c: {e}") from e
        code, text, _ = device.run(["push", str(built), REMOTE], 60)
    if code != 0:
        raise Failed("adb push: " + text.decode("utf-8", "replace").strip()[:200])
    begin = cool(device, args.start_temp, args.cool)
    before, seconds = gpu_errors(device), round(args.minutes * 60)
    device.shell(f"am start -W -n {args.component}", 60)
    print(f"Aqueça a cena por {args.warmup} s: abra a fase, o replay ou o teste que vai se repetir em todas as sessões.")
    time.sleep(args.warmup)
    if not args.yes:
        input("Cena pronta? Tecle Enter para começar a contar: ")
    hz, options = device.refresh(), " ".join(f"--set {o}" for o in args.set)
    device.shell(f"chmod 755 {REMOTE}; rm -f {REMOTE}.txt; setsid {REMOTE} --seconds {seconds} --package {package} {options} "
                 f"--frames-ms {args.frames_ms} > {REMOTE}.txt 2>&1 < /dev/null &")  # fmt: skip
    print(f"Contando {args.minutes:g} min. Pode tirar o cabo e voltar no fim.")
    deadline = time.monotonic() + seconds + args.grace
    while time.monotonic() < deadline:
        time.sleep(min(args.poll, max(0.1, deadline - time.monotonic())))
        code, text, _ = device.run(["shell", f"tail -n 1 {REMOTE}.txt"], 20)
        if code == 0 and text.startswith(b"Z "):
            break
    raw = device.shell(f"cat {REMOTE}.txt", 120)
    device.run(["shell", f"rm -f {REMOTE} {REMOTE}.txt; am force-stop {package}"], 30)
    data = parse(raw)
    after = gpu_errors(device)
    session = dict(schema=1, build_sha=sha, profile=args.profile, device_alias=args.alias, scenario=args.scenario, run=args.run, position=args.position,
                   refresh_hz=hz, ambient_c=args.ambient, start_temp_c=begin, end_temp_c=device.temperature(), cooling=args.cooling, options=args.set,
                   minutes=args.minutes, gpu_errors=None if before is None or after is None else max(0, after - before), synthetic=False, **same)  # fmt: skip
    os.makedirs(out, mode=0o700)
    (out / "bruto.txt").write_text(raw, encoding="utf-8")
    (out / "sessao.json").write_text(json.dumps(session, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    result, why = problem({**data, "gpu_errors": session["gpu_errors"]})
    print(f"{out}: {result}" + (f", {why}" if why else ""))
    return 0 if result == "ok" else 1


# ------------------------------------------------------------------ relatório


def load(folder):
    session = json.loads((folder / "sessao.json").read_text(encoding="utf-8"))
    data = parse((folder / "bruto.txt").read_text(encoding="utf-8"))
    data["gpu_errors"] = session.get("gpu_errors")
    result, why = problem(data)
    return {**session, "data": data, "result": result, "why": why, "metrics": metrics(data)}


def csv_rows(session):
    data, frames = session["data"], len(session["data"]["frames"])
    energy = energy_mwh(data)
    base = {k: session[k] for k in ("build_sha", "profile", "device_alias", "scenario", "run", "refresh_hz", "ambient_c", "start_temp_c", "end_temp_c", *EXTRA)}
    base.update(trace_id="", energy_mwh=f"{1000 * energy / frames:.4f}" if energy and frames else "")  # por mil quadros
    if session["result"] != "ok":
        yield {**base, "primary_metric": "nenhuma", "unit": "ms", "value": 0, "result": session["result"]}
        return
    for name, (value, result) in session["metrics"].items():
        yield {**base, "primary_metric": name, "unit": METRICS[name][0], "value": f"{value:.4f}", "result": result}


SURFACE, INK, MUTED, GRID, COLORS = "#ffffff", "#191919", "#666666", "#e6e6e6", ("#257de0", "#f47230")
PANELS = (("fps", "FPS exibidos", "", None), ("frame_p99_ms", "P99 do tempo de quadro", "ms", None), ("gpu_mhz", "Relógio pedido da GPU", "MHz", None), ("gpu_real_mhz", "Relógio medido da GPU", "MHz", None),
          ("cpu7_mhz", "Relógio do núcleo Prime", "MHz", None), ("gpu_c", "GPU, zona mais quente", "°C", ("limite do kernel", 85)),
          ("batt_c", "Bateria", "°C", ("parada de segurança", 45)))  # fmt: skip


def nice(top):
    """Um teto redondo com quatro divisões inteiras."""
    step = 10 ** math.floor(math.log10(max(top, 1e-9) / 4))
    step *= next(m for m in (1, 2, 2.5, 5, 10) if m * step * 4 >= top)
    return step * 4, step


def chart(pair, title):
    """SVG com um painel por grandeza e o mesmo eixo de tempo. pair: [(nome, linhas de binned())]."""
    width, height, left, right, top, pad = 860, 118, 64, 150, 84, 42
    known = {p[0] for p in PANELS if any(r.get(p[0]) is not None for _, rows in pair for r in rows)}
    # O pedido só aparece quando não há medida: os dois juntos repetiriam a mesma curva.
    panels = [p for p in PANELS if p[0] in known and not (p[0] == "gpu_mhz" and "gpu_real_mhz" in known)]
    end = max(rows[-1]["second"] + STEP for _, rows in pair)
    x = lambda s: left + (width - left - right) * s / end  # noqa: E731
    total = top + len(panels) * (height + pad) + 20
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {total}" width="{width}" height="{total}" '
           f'font-family="system-ui, sans-serif" font-size="12" fill="{INK}">', f'<rect width="{width}" height="{total}" fill="{SURFACE}"/>',
           f'<text x="{left}" y="28" font-size="16" font-weight="600">{title}</text>']  # fmt: skip
    for i, (name, _) in enumerate(pair):
        at = left + i * 260
        out.append(f'<line x1="{at}" x2="{at + 22}" y1="50" y2="50" stroke="{COLORS[i]}" stroke-width="2" stroke-linecap="round"/><text x="{at + 30}" y="54">{name}</text>')
    for n, (key, label, unit, limit) in enumerate(panels):
        base = top + n * (height + pad) + height
        known = [r[key] for _, rows in pair for r in rows if r[key] is not None] + ([limit[1]] if limit else [])
        ceiling, step = nice(max(known))
        y = lambda v: base - height * min(v, ceiling) / ceiling  # noqa: B023, E731
        out.append(f'<text x="{left}" y="{base - height - 8}" font-weight="600">{label}{f" ({unit})" if unit else ""}</text>')
        for k in range(5):
            out.append(f'<line x1="{left}" x2="{width - right}" y1="{y(k * step):.1f}" y2="{y(k * step):.1f}" stroke="{GRID}"/>'
                       f'<text x="{left - 8}" y="{y(k * step) + 4:.1f}" text-anchor="end" fill="{MUTED}">{k * step:g}</text>')  # fmt: skip
        if limit:
            out.append(f'<line x1="{left}" x2="{width - right}" y1="{y(limit[1]):.1f}" y2="{y(limit[1]):.1f}" stroke="{MUTED}" stroke-width="1.5" stroke-dasharray="6 4"/>'
                       f'<text x="{width - right + 8}" y="{y(limit[1]) + 4:.1f}" fill="{MUTED}">{limit[0]}, {limit[1]}</text>')  # fmt: skip
        ends = []
        for i, (_, rows) in enumerate(pair):
            points, pen = [], "M"
            for r in rows:
                if r[key] is None:
                    pen = "M"
                    continue
                points.append(f"{pen}{x(r['second'] + STEP / 2):.1f},{y(r[key]):.1f}")
                pen = "L"
            if points:
                out.append(f'<path d="{"".join(points)}" fill="none" stroke="{COLORS[i]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
                last = next(r for r in reversed(rows) if r[key] is not None)
                ends.append((y(last[key]), x(last["second"] + STEP / 2), i, last[key]))
        # O valor final só ganha rótulo quando os fins ficam longe um do outro e do limite.
        marks = [e[0] for e in ends] + ([y(limit[1])] if limit else [])
        for at, right_x, i, value in ends:
            out.append(f'<circle cx="{right_x:.1f}" cy="{at:.1f}" r="4" fill="{COLORS[i]}" stroke="{SURFACE}" stroke-width="2"/>')
            if sum(1 for m in marks if abs(m - at) < 14) == 1:
                out.append(f'<text x="{width - right + 8}" y="{at + 4:.1f}">{value:.0f}</text>')
        out += [f'<text x="{x(s):.1f}" y="{base + 16}" text-anchor="middle" fill="{MUTED}">{s // 60}</text>' for s in range(0, end + 1, 300 if end > 600 else 60)]
    out.append(f'<text x="{(left + width - right) / 2}" y="{total - 6}" text-anchor="middle" fill="{MUTED}">minutos de sessão</text></svg>')
    return "\n".join(out) + "\n"


def summary(sessions):
    """Tabela com as métricas de cada sessão. Traço é o que não deu para medir."""
    names = [m for m in METRICS if any(m in s["metrics"] for s in sessions)]
    out = ["| Par | Perfil | Resultado | " + " | ".join(f"{m} ({METRICS[m][0]})" for m in names) + " |", "|---|---|---|" + "---:|" * len(names)]
    for s in sessions:
        cells = []
        for m in names:
            value, state = s["metrics"].get(m, (None, ""))
            cells.append("-" if value is None else ("≥ " if state == "censored" else "") + (f"{value:.0f}" if METRICS[m][0] in ("s", "count", "mW") else f"{value:.1f}"))
        out.append(f"| {s['run']} | {s['profile']} | {s['result']}{': ' + s['why'] if s['why'] else ''} | " + " | ".join(cells) + " |")
    return out


def report(args):
    folders = sorted(p.parent for root in args.sessions for p in Path(root).rglob("sessao.json"))
    if not folders:
        raise Failed("não achei nenhuma sessao.json")
    sessions = sorted((load(f) for f in folders), key=lambda s: (s["device_alias"], s["scenario"], s["run"], s["profile"] != args.base, s["profile"]))
    args.out.mkdir(parents=True, exist_ok=True)
    with open(args.out / "medidas.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, FIELDS + EXTRA)
        writer.writeheader()
        writer.writerows(row for s in sessions for row in csv_rows(s))
    with open(args.out / "series.csv", "w", newline="", encoding="utf-8") as f:
        writer = None
        for s in sessions:
            for row in binned(s["data"]):
                row = {"device_alias": s["device_alias"], "scenario": s["scenario"], "run": s["run"], "profile": s["profile"],
                       **{k: v if isinstance(v, int) or v is None else round(v, 3) for k, v in row.items()}}  # fmt: skip
                writer = writer or csv.DictWriter(f, list(row))
                if f.tell() == 0:
                    writer.writeheader()
                writer.writerow(row)
    fake = any(s.get("synthetic") for s in sessions)
    out = ["# Sessões longas", ""]
    if fake:
        out += ["**DADOS SINTÉTICOS.** Estas sessões foram inventadas para provar a ferramenta. Nada aqui foi medido em um r8q.", ""]
    out += summary(sessions) + [""]
    pairs = {}
    for s in sessions:
        pairs.setdefault((s["device_alias"], s["scenario"], s["run"]), {})[s["profile"]] = s
    for (alias, scenario, run), pair in pairs.items():
        shown = [pair[p] for p in (args.base, args.candidate) if p in pair]
        if len(shown) == 2:
            name = f"{alias}-{scenario}-{run:03d}.svg"
            title = f"{scenario}, par {run}, aparelho {alias}" + (" — DADOS SINTÉTICOS" if fake else "")
            (args.out / name).write_text(chart([(s["profile"], binned(s["data"])) for s in shown], title), encoding="utf-8")
            out += [f"![Par {run}: FPS, tempo de quadro, relógios e temperatura ao longo da sessão]({name})", ""]
    out += ["## Onde a GPU passou o tempo", "", "| Par | Perfil | MHz pedidos e parte das amostras | GPU medida ÷ pedida | Prime entregue ÷ pedido |", "|---|---|---|---:|---:|"]
    for s in sessions:
        share = ", ".join(f"{mhz:.0f}: {part:.0f}%" for mhz, part in residency(s["data"], "gpu_cur", 1e6) if part >= 1) or "-"
        asked, got = dict(column(s["data"], "cpu7_req")), dict(column(s["data"], "cpu7_hw"))
        both = [got[t] / asked[t] for t in asked if t in got and asked[t]]
        asked, real, on = (dict(column(s["data"], name)) for name in ("gpu_cur", "gpu_real", "gpu_on"))
        gpu = [real[t] / asked[t] for t in asked if t in real and asked[t] and on.get(t, 0) >= 50]
        out.append(f"| {s['run']} | {s['profile']} | {share} | " + " | ".join(f"{100 * median(r):.0f}%" if r else "-" for r in (gpu, both)) + " |")
    out += ["", "## Custo da coleta", "", "| Par | Perfil | CPU do coletor | CPU do SurfaceFlinger na sessão |", "|---|---|---:|---:|"]
    for s in sessions:
        cost = s["data"]["cost"]
        own, compositor = (f"{100 * (cost[0] + cost[1]) / cost[3]:.2f}% de um núcleo", f"{cost[2] / (cost[3] / 1e4):.1f}% de um núcleo" if cost[2] >= 0 else "-") if cost else ("-", "-")
        out.append(f"| {s['run']} | {s['profile']} | {own} | {compositor} |")
    out += ["", "Definições e limites em `tools/bench_sustained.py --help`. A decisão sai de `tools/bench.py medidas.csv`.", ""]
    (args.out / "relatorio.md").write_text("\n".join(out), encoding="utf-8")
    print(f"{args.out}: {len(sessions)} sessões, {sum(s['result'] == 'ok' for s in sessions)} válidas")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="grava uma sessão")
    r.add_argument("--alias", required=True, help="apelido do aparelho, nunca o número de série")
    r.add_argument("--profile", required=True, help="reference, reference-aa ou o nome do candidato")
    r.add_argument("--run", type=int, required=True, help="número do par")
    r.add_argument("--position", type=int, choices=(1, 2), required=True, help="esta sessão é a primeira ou a segunda do par")
    r.add_argument("--scenario", required=True, help="começa com sustained-, por exemplo sustained-jogo")
    r.add_argument("--component", required=True, help="pacote/.Activity")
    r.add_argument("--ambient", type=float, required=True, help="temperatura do ambiente, em °C")
    r.add_argument("--cooling", default="nenhuma", help="refrigeração externa, por exemplo ventoinha")
    r.add_argument("--set", action="append", default=[], metavar="OPÇÃO=VALOR", help=f"muda só durante a sessão: {', '.join(o for o in OPTIONS if o != 'window-blur')}")
    r.add_argument("--lab", action="store_true", help="aceita --set gpu-turbo=1, que libera os pontos de laboratório da GPU")
    r.add_argument("--minutes", type=float, default=30)
    r.add_argument("--warmup", type=int, default=60, help="segundos para chegar à cena, fora da conta")
    r.add_argument("--start-temp", type=float, help="espera a bateria chegar a esta temperatura, em °C")
    r.add_argument("--cool", type=float, default=1800, help="espera máxima para esfriar, em segundos")
    r.add_argument("--min-battery", type=int, default=60)
    r.add_argument("--frames-ms", type=int, default=500, help="intervalo da leitura de quadros; a lista guarda 127")
    r.add_argument("--poll", type=float, default=30)
    r.add_argument("--grace", type=float, default=600, help="quanto esperar pelo cabo depois do fim, em segundos")
    r.add_argument("--build-sha")
    r.add_argument("--out", type=Path, required=True, help="pasta privada, fora de qualquer repositório")
    r.add_argument("--adb", default="adb")
    r.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    r.add_argument("--serial")
    r.add_argument("--yes", action="store_true")
    p = sub.add_parser("report", help="junta sessões em um relatório sem dados do aparelho")
    p.add_argument("sessions", nargs="+", type=Path)
    p.add_argument("--base", default="reference")
    p.add_argument("--candidate", required=True)
    p.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    try:
        if args.cmd == "report":
            return report(args)
        if not good_alias(args.alias):
            ap.error("o apelido parece um número de série. Use algo como r8q-a")
        if not re.fullmatch(r"[A-Za-z0-9_.]+/[A-Za-z0-9_.$]+", args.component):
            ap.error("componente com caractere inválido")
        if not all(re.fullmatch(r"[a-z0-9-]{1,30}", v) for v in (args.profile, args.scenario, args.cooling)) or not args.scenario.startswith("sustained-"):
            ap.error("perfil, cenário e refrigeração são palavras curtas, e o cenário começa com sustained-")
        for item in args.set:
            name, _, value = item.partition("=")
            if name == "gpu-turbo" and not args.lab:
                ap.error("gpu-turbo tira o limite de fábrica da GPU. Leia docs/OC-R8Q.md e use --lab")
            if (name not in OPTIONS and name != "gpu-turbo") or name == "window-blur" or not re.fullmatch(r"[a-z0-9-]+", value):
                ap.error(f"--set {item}: opção desconhecida")
        if not 0 < args.minutes <= 120 or args.run < 1:
            ap.error("até 120 minutos, e os pares começam em 1")
        args.out = args.out.expanduser().resolve()
        if inside_git(args.out):
            ap.error("a pasta das sessões não pode ficar dentro de um repositório Git")
        device = Device(args.adb, pick(args.adb, args.serial)[0])
        confirm(device, args.yes, "medir")
        return record(device, args, build_sha(device, args.build_sha))
    except Failed as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
