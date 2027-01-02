#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compara dois perfis em rodadas pareadas e aplica as regras de aceite.

    tools/bench.py medidas.csv --base reference --candidate daily --goal app-start
    tools/bench.py medidas.csv --candidate extreme-sustained --goal sustained-jogo --primary low1-last10
    tools/bench.py medidas.csv --candidate daily --goal scroll --aa reference-aa --json saida.json

Só a métrica principal do cenário (--primary) precisa ganhar: 3% ou mais, acima do ruído. As
outras são limites. O que conta como limite depende da política do perfil:

  daily        energia por tarefa até +3%, temperatura final até +2 °C, outra métrica até -2%
  performance  o mesmo, sem limite de energia
  extreme      energia e temperatura entram como custo declarado, não como limite. Só as métricas
               de fluidez são limite, até -5%. Vale para extreme-* e oc-lab

Em qualquer política, um erro de integridade ou uma sessão a mais que falhou no candidato rejeita.
Estes limites são estatísticos. Os de segurança do aparelho ficam em tools/bench_sustained.py.

Aceita com cinco pares válidos ou mais. Nos cenários sustained-*, três pares servem de triagem: o
melhor resultado possível é "promissor", porque três pares nunca chegam a p de 5%.
Saída: 0 aceitar, 1 rejeitar, 3 promissor ou inconclusivo, 2 entrada inválida.
"""
import argparse
import csv
import itertools
import json
import math
import random
import re
import sys
from pathlib import Path
from statistics import median

VERSION = 2
FIELDS = ("build_sha,profile,device_alias,scenario,run,refresh_hz,ambient_c,start_temp_c,end_temp_c,"
          "primary_metric,unit,value,energy_mwh,trace_id,result").split(",")  # fmt: skip
# Condições que têm que ser iguais nos dois lados do par. Um CSV sem elas continua aceito.
SAME = {"app_version": "versão do app", "resolution": "resolução", "brightness": "brilho", "power_source": "alimentação", "cooling": "refrigeração"}
EXTRA = ["position", *SAME, "battery_pct"]

# Métrica: (unidade, direção, papel). +1: maior é melhor. -1: menor é melhor.
# A direção é da métrica, não da unidade: em segundos, abrir um app é menor e resistir ao calor é maior.
# Papel: fluidez entra nos limites do perfil extreme. erro não pode subir em perfil nenhum.
METRICS = {
    "ttid": ("ms", -1, "fluidez"),
    "frame-p50": ("ms", -1, ""), "frame-p95": ("ms", -1, "fluidez"), "frame-p99": ("ms", -1, "fluidez"),
    "frame-p99-last10": ("ms", -1, "fluidez"),
    "missed-frames": ("jank_pct", -1, "fluidez"), "jank": ("jank_pct", -1, "fluidez"), "jank-last10": ("jank_pct", -1, "fluidez"),
    "fps-avg": ("fps", 1, ""), "fps-first": ("fps", 1, ""), "fps-last10": ("fps", 1, "fluidez"),
    "low1": ("fps", 1, ""), "low1-last10": ("fps", 1, "fluidez"), "fps-worst-window": ("fps", 1, "fluidez"),
    "score": ("score", 1, ""), "time-to-throttle": ("s", 1, ""), "load-time": ("s", -1, ""),
    "touch-latency": ("ms", -1, "fluidez"),
    "read-4k-p50": ("ms", -1, ""), "read-4k-p99": ("ms", -1, "fluidez"), "write-4k-p50": ("ms", -1, ""), "write-512k": ("MB/s", 1, ""),
    "read-seq": ("MB/s", 1, ""), "mem-latency": ("ns", -1, ""), "mem-copy": ("MB/s", 1, ""), "mem-read": ("MB/s", 1, ""),
    "cpu-time": ("cpu_pct", -1, ""), "power-avg": ("mW", -1, ""), "battery-drain": ("pct_per_h", -1, ""), "temp-max": ("C", -1, ""),
    "gpu-errors": ("count", -1, "erro"), "render-errors": ("count", -1, "erro"), "checksum-errors": ("count", -1, "erro"),
}  # fmt: skip
# Estas chegam a zero de verdade, então a conta é em pontos, não em porcentagem: (ganho mínimo, piora máxima).
ABSOLUTE = {"jank_pct": (0.5, 0.5), "count": (1, 0)}
PRIMARY = {"app-start": "ttid", "scroll": "frame-p99", "shade": "missed-frames", "sustained": "fps-last10", "burst": "fps-first"}
POLICIES = {
    "daily": {"energy": 3.0, "temp": 2.0, "other": 2.0, "only": None},
    "performance": {"energy": None, "temp": 2.0, "other": 2.0, "only": None},
    "extreme": {"energy": None, "temp": None, "other": 5.0, "only": "fluidez"},
}
GAIN, ALPHA = 3.0, 0.05
PAIR_START, PAIR_AMBIENT, PAIR_BATTERY = 1.5, 2.0, 10
EXACT_PAIRS, FLIPS, SEED = 16, 100_000, 20261231


class Invalid(ValueError):
    pass


def good_alias(text):
    """Apelido curto que não tem a forma de um número de série da Samsung nem de um IMEI."""
    return bool(re.fullmatch(r"[a-z0-9-]{1,20}", text)) and not re.fullmatch(r"r[a-z0-9]{10}|\d{8,}", text)


def number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text!r} não é um número finito")
    return value


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames not in (FIELDS, FIELDS + EXTRA):
            raise Invalid(f"cabeçalho diferente do combinado: {','.join(reader.fieldnames or [])}")
        rows, builds = [], {}
        for n, row in enumerate(reader, 2):
            where = f"linha {n}"
            if None in row or None in row.values():
                raise Invalid(f"{where}: número de colunas errado")
            if not re.fullmatch(r"[0-9a-f]{7,40}", row["build_sha"]):
                raise Invalid(f"{where}: build_sha inválido")
            if not good_alias(row["device_alias"]):
                raise Invalid(f"{where}: device_alias parece um número de série, use um apelido")
            metric, result = row["primary_metric"], row["result"]
            if result not in ("ok", "censored", "invalid", "fail"):
                raise Invalid(f"{where}: result tem que ser ok, censored, invalid ou fail")
            if result in ("ok", "censored"):
                if metric not in METRICS:
                    raise Invalid(f"{where}: métrica {metric!r} sem direção definida em METRICS")
                if row["unit"] != METRICS[metric][0]:
                    raise Invalid(f"{where}: {metric} é medida em {METRICS[metric][0]}, não em {row['unit']}")
                if result == "censored" and metric != "time-to-throttle":
                    raise Invalid(f"{where}: só time-to-throttle pode ser censurada")
            try:
                for key in ("refresh_hz", "ambient_c", "start_temp_c", "end_temp_c", "value"):
                    row[key] = number(row[key])
                row["energy_mwh"] = number(row["energy_mwh"]) if row["energy_mwh"].strip() else None
                row["run"] = int(row["run"])
                row["battery_pct"] = number(row["battery_pct"]) if row.get("battery_pct") else None
                row["position"] = int(row["position"]) if row.get("position") else None
            except ValueError as e:
                raise Invalid(f"{where}: {e}") from e
            low = row["value"] < 0 if row["unit"] in ABSOLUTE else row["value"] <= 0
            if result in ("ok", "censored") and low:
                raise Invalid(f"{where}: value tem que ser positivo")
            if builds.setdefault((row["profile"], row["device_alias"]), row["build_sha"]) != row["build_sha"]:
                raise Invalid(f"{where}: {row['profile']} tem medidas de duas builds no mesmo aparelho. Separe em outro CSV")
            rows.append(row)
    if not rows:
        raise Invalid("nenhuma medida")
    return rows


def sign_flip_p(gains):
    """Chance de um ganho médio igual ou maior se o sinal de cada par fosse sorteado.

    Exata até EXACT_PAIRS pares. Acima disso sorteia com semente fixa, sempre com todos os pares. A
    ordem em que eles chegam não muda o resultado.
    """
    sizes, total = sorted(abs(g) for g in gains), sum(gains)
    edge = total - 1e-9 * max(1.0, sum(sizes))
    if len(sizes) <= EXACT_PAIRS:
        hits = sum(1 for signs in itertools.product((1, -1), repeat=len(sizes)) if sum(s * g for s, g in zip(signs, sizes)) >= edge)
        return hits / 2 ** len(sizes)
    draw, full, hits = random.Random(SEED), sum(sizes), 0
    for _ in range(FLIPS):
        bits = draw.getrandbits(len(sizes))
        hits += full - 2 * sum(g for i, g in enumerate(sizes) if bits >> i & 1) >= edge
    return (hits + 1) / (FLIPS + 1)


def sign_p(signs):
    """Teste do sinal, para quando parte dos valores só tem um limite inferior. Empates saem."""
    signs = [s for s in signs if s]
    wins = sum(1 for s in signs if s > 0)
    return sum(math.comb(len(signs), k) for k in range(wins, len(signs) + 1)) / 2 ** len(signs)


def gain(a, b):
    """(ganho, sinal) do par. Com um lado censurado, o ganho é um limite e só o sinal vale."""
    unit, way, _ = METRICS[a["primary_metric"]]
    diff = (b["value"] - a["value"]) * way
    if a["result"] == b["result"] == "censored":
        diff = 0
    elif a["result"] == "censored":  # a referência resistiu pelo menos tanto quanto o valor dela
        diff = min(diff, 0)
    elif b["result"] == "censored":
        diff = max(diff, 0)
    size = diff if unit in ABSOLUTE else diff / a["value"] * 100
    return size, (diff > 0) - (diff < 0)


def why_not(a, b):
    """Motivo para o par não valer, ou vazio."""
    if not a or not b:
        return "sem par"
    if "fail" in (a["result"], b["result"]):
        return "sessão que falhou"
    if "invalid" in (a["result"], b["result"]):
        return "rodada inválida"
    if a["refresh_hz"] != b["refresh_hz"]:
        return "taxa de atualização diferente"
    if abs(a["start_temp_c"] - b["start_temp_c"]) > PAIR_START:
        return "temperatura inicial diferente"
    if abs(a["ambient_c"] - b["ambient_c"]) > PAIR_AMBIENT:
        return "ambiente diferente"
    for key, name in SAME.items():
        if a.get(key) != b.get(key):
            return f"{name} diferente"
    if a["battery_pct"] is not None and b["battery_pct"] is not None and abs(a["battery_pct"] - b["battery_pct"]) > PAIR_BATTERY:
        return "nível de bateria diferente"
    return ""


def pairs_of(rows, base, candidate):
    """Pares por aparelho, cenário, métrica e rodada."""
    groups, seen = {}, set()
    for r in rows:
        if r["profile"] in (base, candidate) and r["result"] in ("ok", "censored"):
            key = (r["device_alias"], r["scenario"], r["primary_metric"], r["run"], r["profile"])
            if key in seen:
                raise Invalid(f"medida repetida: {key[1]}, {key[2]}, rodada {key[3]}, {key[4]}")
            seen.add(key)
            groups.setdefault(key[:3], {}).setdefault(r["run"], {})[r["profile"]] = r
    # Uma rodada que falhou não tem métrica própria: ela ocupa o lugar dela em todas as do cenário.
    for r in rows:
        if r["profile"] in (base, candidate) and r["result"] in ("fail", "invalid"):
            for (alias, scenario, _), pairs in groups.items():
                if (alias, scenario) == (r["device_alias"], r["scenario"]):
                    pairs.setdefault(r["run"], {}).setdefault(r["profile"], r)
    return groups


def failures(rows, base, candidate):
    """Sessões que falharam, por aparelho e cenário: {(aparelho, cenário): [referência, candidato]}."""
    out = {}
    for r in rows:
        if r["result"] == "fail" and r["profile"] in (base, candidate):
            out.setdefault((r["device_alias"], r["scenario"]), [set(), set()])[r["profile"] == candidate].add(r["run"])
    return {k: [len(a), len(b)] for k, (a, b) in out.items()}


def compare(rows, base, candidate, aa=None):
    """Uma linha por aparelho, cenário e métrica, só com pares comparáveis."""
    noise = {}
    if aa:
        for key, pairs in pairs_of(rows, base, aa).items():
            sizes = sorted(abs(gain(p[base], p[aa])[0]) for p in pairs.values() if not why_not(p.get(base), p.get(aa)))
            if sizes:
                noise[key] = sizes[max(0, math.ceil(0.95 * len(sizes)) - 1)], len(sizes)
    own = {(r["device_alias"], r["scenario"], r["run"]) for r in rows if r["profile"] == aa}
    out = []
    for key, pairs in sorted(pairs_of(rows, base, candidate).items()):
        alias, scenario, metric = key
        pairs = {run: p for run, p in pairs.items() if candidate in p or (alias, scenario, run) not in own}  # rodada A/A não é par perdido
        unit, _, role = METRICS[metric]
        gains, signs, energy, temp, values, order, dropped, bound = [], [], [], [], [], [], {}, False
        for pair in pairs.values():
            a, b = pair.get(base), pair.get(candidate)
            reason = why_not(a, b)
            if reason:
                dropped[reason] = dropped.get(reason, 0) + 1
                continue
            size, sign = gain(a, b)
            gains.append(size)
            signs.append(sign)
            bound |= "censored" in (a["result"], b["result"])
            values.append(a["value"])
            temp.append(b["end_temp_c"] - a["end_temp_c"])
            if a["position"] and b["position"]:
                order.append(1 if a["position"] < b["position"] else -1)
            if a["energy_mwh"] and b["energy_mwh"]:
                energy.append((b["energy_mwh"] / a["energy_mwh"] - 1) * 100)
        line = {"device": alias, "scenario": scenario, "metric": metric, "unit": unit, "role": role, "pairs": len(gains), "dropped": dropped}
        if gains:
            center = median(values)
            spread = 1.4826 * median(abs(v - center) for v in values)
            line.update(
                gain=median(gains), points=unit in ABSOLUTE, bound=bound, noise=spread if unit in ABSOLUTE else spread / center * 100,
                aa=noise.get(key, (None, 0))[0], aa_pairs=noise.get(key, (None, 0))[1], base_median=center,
                p=sign_p(signs) if bound else sign_flip_p(gains), all_better=min(signs) > 0, temp_c=median(temp),
                energy_pct=median(energy) if len(energy) == len(gains) else None, unbalanced=bool(order) and abs(sum(order)) > 1,
            )  # fmt: skip
        out.append(line)
    return out


def primary_of(lines, goal, given):
    found = sorted({x["metric"] for x in lines if x["scenario"] == goal})
    if not found:
        raise Invalid(f"nenhuma medida do cenário {goal}")
    wanted = given or next((m for prefix, m in PRIMARY.items() if goal == prefix or goal.startswith(prefix + "-")), None)
    if wanted in found:
        return wanted
    if given or len(found) > 1:
        raise Invalid(f"{goal} tem {', '.join(found)}. Escolha a métrica principal com --primary")
    return found[0]


def show(value, x=None, sign=True):
    if value is None:
        return "-"
    unit = "" if x is None else " p.p." if x["unit"] == "jank_pct" else "" if x["points"] else "%"
    return f"{value:{'+' if sign else ''}.1f}{unit}"


def decide(lines, goal, primary, policy, failed=None):
    """Devolve (decisão, motivos, custos)."""
    rule, reject, unsure, good, costs = POLICIES[policy], [], [], [], []
    for (alias, scenario), (base, candidate) in sorted((failed or {}).items()):
        if candidate > base:
            reject.append(f"{alias}, {scenario}: {candidate} sessão(ões) do candidato falharam, contra {base} da referência")
        elif base:
            unsure.append(f"{alias}, {scenario}: {base} sessão(ões) da referência falharam, resolva isso antes de comparar")
    several = len({x["device"] for x in lines}) > 1
    for x in lines:
        name = (f"{x['device']}, " if several else "") + f"{x['scenario']}/{x['metric']}"
        triage = x["scenario"].startswith("sustained-")
        need, is_goal = 3 if triage else 5, x["scenario"] == goal and x["metric"] == primary
        if x["pairs"] < need:
            unsure.append(f"{name}: {x['pairs']} pares válidos, são precisos {need}")
            continue
        size, noise = show(x["gain"], x), max(x["noise"], x["aa"] or 0)
        if x["role"] == "erro":
            if x["gain"] < 0:
                reject.append(f"{name}: {-x['gain']:.0f} erro(s) a mais por sessão")
            continue
        if rule["temp"] is not None and x["temp_c"] > rule["temp"]:
            reject.append(f"{name}: {x['temp_c']:+.1f} °C no fim, limite {rule['temp']:+.0f}")
        if rule["energy"] is not None and x["energy_pct"] is not None and x["energy_pct"] > rule["energy"]:
            reject.append(f"{name}: {x['energy_pct']:+.1f}% de energia por tarefa, limite {rule['energy']:+.0f}%")
        if rule["energy"] is not None and x["energy_pct"] is None:
            unsure.append(f"{name}: sem energia em todos os pares")
        if is_goal and rule["temp"] is None:
            energy = "energia não medida" if x["energy_pct"] is None else f"{x['energy_pct']:+.1f}% de energia por tarefa"
            costs.append(f"{name}: {energy}, {x['temp_c']:+.1f} °C no fim")
        if x["unbalanced"]:
            unsure.append(f"{name}: um dos perfis rodou primeiro vezes demais, alterne a ordem")
        least, worst = ABSOLUTE.get(x["unit"], (GAIN, rule["other"]))
        if is_goal:
            if x["points"] and not x["base_median"]:
                unsure.append(f"{name}: a referência já está em zero, não há o que ganhar")
            elif x["gain"] < least and not (x["bound"] and x["all_better"]):
                reject.append(f"{name}: ganho de {size}, mínimo {show(least, x)}")
            elif not (x["bound"] or x["gain"] > noise) or not (x["p"] <= ALPHA if x["pairs"] >= 5 else x["all_better"]):
                unsure.append(f"{name}: ganho de {size} não se separa do ruído de {show(noise, x, False)}")
            elif x["pairs"] < 5:
                good.append(f"{name}: ganho de {size} em {x['pairs']} pares. Com menos de 5 não há p de 5%, amplie para confirmar")
        elif rule["only"] in (None, x["role"]) and -x["gain"] >= worst and x["gain"] < 0:
            (reject if -x["gain"] > noise else unsure).append(f"{name}: piora de {size}, limite {show(-worst, x)}")
    decision = "rejeitar" if reject else "inconclusivo" if unsure else "promissor" if good else "aceitar"
    return decision, reject + unsure + good, costs


def report(lines, decision, why, costs, args, rows):
    builds = {p: sorted({r["build_sha"][:12] for r in rows if r["profile"] == p}) for p in (args.base, args.candidate)}
    out = [f"# {args.candidate} contra {args.base}", "", f"Decisão: **{decision}**. Meta: `{args.goal}/{args.primary}`. "
           f"Política: {args.policy}. Análise v{VERSION}.", ""]  # fmt: skip
    out += [f"- {p}: build {', '.join(b)}" for p, b in builds.items()] + [""]
    out += [f"- {w}" for w in why] + ([""] if why else [])
    if costs:
        out += ["**Custo declarado**", "", *(f"- {c}" for c in costs), ""]
    out += ["| Aparelho | Cenário | Métrica | Papel | Pares | Ganho | Ruído | A/A | p | Energia % | Final °C |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]  # fmt: skip
    for x in lines:
        role = "meta" if (x["scenario"], x["metric"]) == (args.goal, args.primary) else x["role"] or "-"
        size = ("≥ " if x.get("bound") else "") + show(x.get("gain"), x) if x["pairs"] else "-"
        out.append(f"| {x['device']} | {x['scenario']} | {x['metric']} ({x['unit']}) | {role} | {x['pairs']} | {size} | "
                   f"{show(x.get('noise'), x, False) if x['pairs'] else '-'} | {show(x.get('aa'), x, False) if x['pairs'] else '-'} | "
                   f"{'-' if x.get('p') is None else format(x['p'], '.3f')} | {show(x.get('energy_pct'))} | {show(x.get('temp_c'))} |")  # fmt: skip
    dropped = [f"- {x['scenario']}/{x['metric']}: {n} descartado(s), {why_}" for x in lines for why_, n in x["dropped"].items()]
    notes = [] if any(x.get("aa") is not None for x in lines) else ["- Sem rodadas A/A. O ruído vem só da dispersão da referência."]
    if any(x["pairs"] > EXACT_PAIRS for x in lines):
        notes.append(f"- Acima de {EXACT_PAIRS} pares, p vem de {FLIPS} sorteios com a semente {SEED}.")
    return "\n".join(out + [""] + dropped + notes) + "\n"


def policy_of(candidate, given):
    if given:
        return given
    if candidate in POLICIES:
        return candidate
    return "extreme" if candidate.startswith(("extreme-", "oc-lab")) else "performance"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--base", default="reference")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--goal", required=True, help="cenário que a mudança promete melhorar")
    ap.add_argument("--primary", help="métrica que tem que ganhar; o padrão depende do cenário")
    ap.add_argument("--policy", choices=POLICIES, help="limites a aplicar; o padrão sai do nome do candidato")
    ap.add_argument("--aa", metavar="PERFIL", help="segunda metade dos pares A/A, para medir o ruído")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    args.policy = policy_of(args.candidate, args.policy)
    try:
        rows = load(args.csv)
        lines = compare(rows, args.base, args.candidate, args.aa)
        args.primary = primary_of(lines, args.goal, args.primary)
        decision, why, costs = decide(lines, args.goal, args.primary, args.policy, failures(rows, args.base, args.candidate))
    except (OSError, Invalid, csv.Error, UnicodeDecodeError) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2
    sys.stdout.write(report(lines, decision, why, costs, args, rows))
    if args.json:
        args.json.write_text(json.dumps({"version": VERSION, "decision": decision, "policy": args.policy, "goal": args.goal, "primary": args.primary,
                                         "seed": SEED, "why": why, "costs": costs, "lines": lines}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")  # fmt: skip
    return {"aceitar": 0, "rejeitar": 1, "promissor": 3, "inconclusivo": 3}[decision]


if __name__ == "__main__":
    sys.exit(main())
