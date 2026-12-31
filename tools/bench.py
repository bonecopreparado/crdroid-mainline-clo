#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compara dois perfis em rodadas pareadas e aplica as regras de aceite.

    tools/bench.py medidas.csv --base reference --candidate daily --goal app-start
    tools/bench.py medidas.csv --base reference --candidate daily --goal app-start --json saida.json

Aceita só com cinco pares válidos ou mais (três nos cenários sustained-*), ganho
de 3% ou mais na meta, acima do ruído e sem piora: energia por tarefa até +3%,
outra métrica até -2%, temperatura final até +2 °C. O que não der para afirmar
sai como inconclusivo. Saída: 0 aceitar, 1 rejeitar, 3 inconclusivo, 2 entrada
inválida.
"""
import argparse
import csv
import itertools
import json
import re
import sys
from pathlib import Path
from statistics import median

VERSION = 1
FIELDS = ("build_sha,profile,device_alias,scenario,run,refresh_hz,ambient_c,start_temp_c,end_temp_c,"
          "primary_metric,unit,value,energy_mwh,trace_id,result").split(",")  # fmt: skip
# +1: maior é melhor. -1: menor é melhor. Unidade nova tem que entrar aqui de propósito.
UNITS = {"fps": 1, "score": 1, "MB/s": 1, "iops": 1, "ms": -1, "s": -1, "jank_pct": -1, "cpu_pct": -1,
         "mW": -1, "mAh": -1, "pct_per_h": -1, "MiB": -1, "count": -1}  # fmt: skip
GAIN, ENERGY, OTHER, TEMP = 3.0, 3.0, -2.0, 2.0
PAIR_START, PAIR_AMBIENT = 1.5, 2.0


class Invalid(ValueError):
    pass


def good_alias(text):
    """Apelido curto que não tem a forma de um número de série da Samsung nem de um IMEI."""
    return bool(re.fullmatch(r"[a-z0-9-]{1,20}", text)) and not re.fullmatch(r"r[a-z0-9]{10}|\d{8,}", text)


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIELDS:
            raise Invalid(f"cabeçalho diferente do combinado: {','.join(reader.fieldnames or [])}")
        rows = []
        for n, row in enumerate(reader, 2):
            where = f"linha {n}"
            if None in row or None in row.values():
                raise Invalid(f"{where}: número de colunas errado")
            if not re.fullmatch(r"[0-9a-f]{7,40}", row["build_sha"]):
                raise Invalid(f"{where}: build_sha inválido")
            if not good_alias(row["device_alias"]):
                raise Invalid(f"{where}: device_alias parece um número de série, use um apelido")
            if row["unit"] not in UNITS:
                raise Invalid(f"{where}: unidade {row['unit']!r} sem direção definida em UNITS")
            if row["result"] not in ("ok", "invalid", "fail"):
                raise Invalid(f"{where}: result tem que ser ok, invalid ou fail")
            try:
                for key in ("refresh_hz", "ambient_c", "start_temp_c", "end_temp_c", "value"):
                    row[key] = float(row[key])
                row["energy_mwh"] = float(row["energy_mwh"]) if row["energy_mwh"].strip() else None
                row["run"] = int(row["run"])
            except ValueError as e:
                raise Invalid(f"{where}: {e}") from e
            if row["result"] == "ok" and row["value"] <= 0:
                raise Invalid(f"{where}: value tem que ser positivo")
            rows.append(row)
    if not rows:
        raise Invalid("nenhuma medida")
    return rows


def sign_flip_p(gains):
    """Chance de um ganho médio igual ou maior se o sinal de cada par fosse sorteado."""
    n, total = len(gains), sum(gains)
    if n > 16:
        gains, n = gains[:16], 16
        total = sum(gains)
    hits = sum(1 for signs in itertools.product((1, -1), repeat=n) if sum(s * abs(g) for s, g in zip(signs, gains)) >= total - 1e-12)
    return hits / 2**n


def compare(rows, base, candidate):
    """Uma linha por cenário e métrica, só com pares comparáveis."""
    groups, seen = {}, set()
    for r in rows:
        if r["profile"] in (base, candidate):
            key = (r["device_alias"], r["scenario"], r["primary_metric"], r["unit"], r["run"], r["profile"])
            if key in seen:
                raise Invalid(f"medida repetida: {key[1]}, {key[2]}, rodada {key[4]}, {key[5]}")
            seen.add(key)
            groups.setdefault((r["scenario"], r["primary_metric"], r["unit"]), {}).setdefault((r["device_alias"], r["run"]), {})[r["profile"]] = r
    out = []
    for (scenario, metric, unit), pairs in sorted(groups.items()):
        gains, energy, temp, values, dropped = [], [], [], [], {}
        for pair in pairs.values():
            a, b = pair.get(base), pair.get(candidate)
            reason = (
                "sem par" if not a or not b
                else "resultado diferente de ok" if a["result"] != "ok" or b["result"] != "ok"
                else "taxa de atualização diferente" if a["refresh_hz"] != b["refresh_hz"]
                else "temperatura inicial diferente" if abs(a["start_temp_c"] - b["start_temp_c"]) > PAIR_START
                else "ambiente diferente" if abs(a["ambient_c"] - b["ambient_c"]) > PAIR_AMBIENT
                else ""
            )  # fmt: skip
            if reason:
                dropped[reason] = dropped.get(reason, 0) + 1
                continue
            gains.append((b["value"] / a["value"] - 1) * 100 * UNITS[unit])
            values.append(a["value"])
            temp.append(b["end_temp_c"] - a["end_temp_c"])
            if a["energy_mwh"] and b["energy_mwh"]:
                energy.append((b["energy_mwh"] / a["energy_mwh"] - 1) * 100)
        line = {"scenario": scenario, "metric": metric, "unit": unit, "pairs": len(gains), "dropped": dropped}
        if gains:
            center = median(values)
            line.update(
                gain_pct=median(gains), noise_pct=1.4826 * median(abs(v - center) for v in values) / center * 100,
                p=sign_flip_p(gains), all_better=min(gains) > 0, temp_c=median(temp),
                energy_pct=median(energy) if len(energy) == len(gains) else None,
            )  # fmt: skip
        out.append(line)
    return out


def decide(lines, goal, candidate):
    """Devolve (decisão, motivos)."""
    goals = [x for x in lines if x["scenario"] == goal]
    if not goals:
        raise Invalid(f"nenhuma medida do cenário {goal}")
    reject, unsure = [], []
    for x in lines:
        name = f"{x['scenario']}/{x['metric']}"
        need = 3 if x["scenario"].startswith("sustained-") else 5
        if x["pairs"] < need:
            unsure.append(f"{name}: {x['pairs']} pares válidos, são precisos {need}")
            if not x["pairs"]:
                continue
        enough = x["pairs"] >= need
        if enough and x["temp_c"] > TEMP:
            reject.append(f"{name}: {x['temp_c']:+.1f} °C no fim, limite {TEMP:+.0f}")
        if enough and candidate == "daily" and x["energy_pct"] is not None and x["energy_pct"] > ENERGY:
            reject.append(f"{name}: {x['energy_pct']:+.1f}% de energia por tarefa, limite {ENERGY:+.0f}%")
        if candidate == "daily" and x["energy_pct"] is None:
            unsure.append(f"{name}: sem energia em todos os pares")
        solid = x["gain_pct"] > x["noise_pct"] and (x["p"] <= 0.05 if x["pairs"] >= 5 else x["all_better"])
        if x["scenario"] == goal:
            if enough and x["gain_pct"] < GAIN:
                reject.append(f"{name}: ganho de {x['gain_pct']:+.1f}%, mínimo {GAIN:+.0f}%")
            elif enough and not solid:
                unsure.append(f"{name}: ganho de {x['gain_pct']:+.1f}% não se separa do ruído de {x['noise_pct']:.1f}%")
        elif enough and x["gain_pct"] <= OTHER:
            (reject if -x["gain_pct"] > x["noise_pct"] else unsure).append(f"{name}: piora de {x['gain_pct']:.1f}%, limite {OTHER:.0f}%")
    return ("rejeitar", reject + unsure) if reject else ("inconclusivo", unsure) if unsure else ("aceitar", [])


def show(value, text="{:+.1f}"):
    return "-" if value is None else text.format(value)


def report(lines, decision, why, args, rows):
    builds = {p: sorted({r["build_sha"][:12] for r in rows if r["profile"] == p}) for p in (args.base, args.candidate)}
    out = [f"# {args.candidate} contra {args.base}", "", f"Decisão: **{decision}**. Meta: `{args.goal}`. Análise v{VERSION}.", ""]
    out += [f"- {p}: build {', '.join(b)}" for p, b in builds.items()] + [""]
    out += [f"- {w}" for w in why] + ([""] if why else [])
    out += ["| Cenário | Métrica | Pares | Ganho % | Ruído % | p | Energia % | Final °C |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for x in lines:
        out.append(f"| {x['scenario']} | {x['metric']} ({x['unit']}) | {x['pairs']} | {show(x.get('gain_pct'))} | {show(x.get('noise_pct'), '{:.1f}')} | "
                   f"{show(x.get('p'), '{:.3f}')} | {show(x.get('energy_pct'))} | {show(x.get('temp_c'))} |")  # fmt: skip
    dropped = [f"- {x['scenario']}/{x['metric']}: {n} descartado(s), {why_}" for x in lines for why_, n in x["dropped"].items()]
    return "\n".join(out + ([""] + dropped if dropped else [])) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--base", default="reference")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--goal", required=True, help="cenário que a mudança promete melhorar")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    try:
        rows = load(args.csv)
        lines = compare(rows, args.base, args.candidate)
        decision, why = decide(lines, args.goal, args.candidate)
    except (OSError, Invalid, csv.Error, UnicodeDecodeError) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2
    sys.stdout.write(report(lines, decision, why, args, rows))
    if args.json:
        args.json.write_text(json.dumps({"version": VERSION, "decision": decision, "why": why, "lines": lines}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"aceitar": 0, "rejeitar": 1, "inconclusivo": 3}[decision]


if __name__ == "__main__":
    sys.exit(main())
