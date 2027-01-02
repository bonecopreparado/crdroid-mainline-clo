#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mapa M0: quem controla CPU, L3, LLCC, DDR e GPU neste r8q, e o que dá para medir em cada um.

    tools/soc_map.py --alias r8q-a --out r8q-a.json --md r8q-a.md
    tools/soc_map.py --list

Só lê, e só a lista abaixo. Nunca percorre o debugfs. Quase tudo ali pede shell root, que este script
não ativa: o que for negado sai como "negado". Não lê fusíveis, número de série nem IMEI. A classe da
GPU é deduzida das frequências que o driver oferece.

O arquivo serve de entrada para tools/gpu_opp.py. As unidades ficam em colunas separadas: Hz é relógio,
kB/s é pedido de banda, e nenhum pedido de banda prova que a RAM mudou de frequência.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import good_alias  # noqa: E402
from collect_logs import Adb, confirm, pick  # noqa: E402

CPU = "/sys/devices/system/cpu/cpufreq/policy{}"
GPU = "/sys/class/devfreq/3d00000.gpu"
OPP = "/sys/kernel/debug/opp/3d00000.gpu"
READS = {
    **{f"cpu{n}": f"cd {CPU.format(n)} && for f in related_cpus scaling_available_frequencies scaling_boost_frequencies cpuinfo_max_freq scaling_max_freq "
       "scaling_governor scaling_cur_freq cpuinfo_cur_freq stats/time_in_state; do echo \"== $f\"; cat $f; done" for n in (0, 4, 7)},
    "gpu": f"cd {GPU} && for f in available_frequencies governor min_freq max_freq cur_freq target_freq trans_stat; do echo \"== $f\"; cat $f; done",
    # Um nível, com nomes fixos. Só aparecem aqui os pontos que o driver aceitou para esta classe.
    "gpu-pontos": f"cd {OPP} && for d in opp:*; do echo \"$d $(cat $d/rate_hz) $(cat $d/level) $(cat $d/available) $(cat $d/turbo)\"; done",
    "gpu-turbo": "cat /sys/bus/platform/devices/3d00000.gpu/turbo",
    # Níveis de tensão que o RPMh deste aparelho conhece, em hexadecimal de 16 bits.
    "tensoes": r"grep -aE '(gfx|mx|cx)\.lvl' /sys/kernel/debug/cmd-db",
    "dram": "cat /sys/kernel/debug/qcom_smem/dram_frequencies",
    "banda": "cat /sys/kernel/debug/interconnect/interconnect_summary",
    "termico": "for z in /sys/class/thermal/thermal_zone*; do echo \"$(cat $z/type) $(cat $z/temp)\"; done",
    "dissipadores": "for c in /sys/class/thermal/cooling_device*; do echo \"$(cat $c/type) $(cat $c/cur_state) $(cat $c/max_state)\"; done",
    "grupos": "for g in top-app foreground system background system-background dex2oat; do echo \"$g $(cat /dev/cpuctl/$g/cpu.shares)\"; done",
    # Fica só a soma por núcleo de cada tipo de aparelho, não a lista.
    "interrupcoes": "cat /proc/interrupts",
    "escalonador": "cat /proc/sys/kernel/sched_energy_aware /sys/kernel/debug/sched/base_slice_ns",
    "memoria": "cat /sys/kernel/mm/lru_gen/enabled /proc/sys/vm/page-cluster /sys/block/zram0/comp_algorithm; grep -E 'MemTotal|SwapTotal' /proc/meminfo",
    "disco": "cat /sys/block/sda/queue/scheduler /sys/block/sda/queue/nr_requests",
}  # fmt: skip


# O nome que cada driver dá à interrupção, como aparece no fim da linha.
SOURCES = {"ufs": r"ufshcd", "gpu": r"\bgpu|3d00000", "tela": r"mdss|dpu|dsi|ae0[0-9a-f]{5}", "usb": r"dwc3|xhci", "pcie": r"pcie|mhi|ath11k|PCI-MSI"}


def interrupts(text):
    """Interrupções de aparelhos em cada núcleo. Relógio, IPI e contadores próprios de núcleo ficam de fora."""
    lines = text.splitlines()
    cores = len(re.findall(r"CPU\d+", lines[0])) if lines else 0
    out = {name: [0] * cores for name in ("total", *SOURCES)}
    for line in lines[1:]:
        m = re.match(r"\s*\d+:\s+((?:\d+\s+){%d})(.*)" % cores, line) if cores else None
        if not m or re.search(r"arch_timer|arm-pmu|\bIPI\b|ipi", m[2]):
            continue
        counts = [int(x) for x in m[1].split()]
        for name in ("total", *(k for k, pattern in SOURCES.items() if re.search(pattern, m[2]))):
            out[name] = [a + b for a, b in zip(out[name], counts)]
    return {k: v for k, v in out.items() if sum(v)}


def blocks(text):
    """{nome: conteúdo} do que veio com '== nome'."""
    out, name = {}, None
    for line in text.splitlines():
        if line.startswith("== "):
            name = line[3:]
            out[name] = []
        elif name:
            out[name].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def numbers(text):
    return [int(x) for x in re.findall(r"(?<![\w.])\d+(?![\w.])", text or "")]


def parse(raw):
    """Transforma o texto em números. O que não veio fica de fora, sem valor inventado."""
    out = {"cpu": {}, "denied": sorted(k for k, v in raw.items() if v is None)}
    for n in (0, 4, 7):
        b = blocks(raw.get(f"cpu{n}") or "")
        if b:
            out["cpu"][str(n)] = {
                "cpus": b.get("related_cpus", ""), "khz": sorted(numbers(b.get("scaling_available_frequencies"))), "boost_khz": numbers(b.get("scaling_boost_frequencies")),
                "max_khz": (numbers(b.get("cpuinfo_max_freq")) or [None])[0], "limit_khz": (numbers(b.get("scaling_max_freq")) or [None])[0],
                "governor": b.get("scaling_governor", ""), "requested_khz": (numbers(b.get("scaling_cur_freq")) or [None])[0],
                "hardware_khz": (numbers(b.get("cpuinfo_cur_freq")) or [None])[0],
            }  # fmt: skip
    b = blocks(raw.get("gpu") or "")
    if b:
        out["gpu"] = {"hz": sorted(numbers(b.get("available_frequencies"))), "governor": b.get("governor", ""), "limit_hz": (numbers(b.get("max_freq")) or [None])[0],
                      "current_hz": (numbers(b.get("cur_freq")) or [None])[0]}  # fmt: skip
        points = [line.split() for line in (raw.get("gpu-pontos") or "").splitlines() if line.count(" ") == 4]
        out["gpu"]["points"] = [{"hz": int(p[1]), "level": int(p[2]), "available": p[3] == "Y", "turbo": p[4] == "Y"} for p in points]
    levels = {}
    for name, data in re.findall(r"(gfx|mx|cx)\.lvl\s*\[([0-9a-f ]+)\]", raw.get("tensoes") or ""):
        got = bytes.fromhex(data.replace(" ", ""))
        values = [int.from_bytes(got[i : i + 2], "little") for i in range(0, len(got) - 1, 2)]
        levels[name] = [v for i, v in enumerate(values) if v or not i]  # zeros no fim são preenchimento
    if levels:
        out["levels"] = levels
    if raw.get("dram"):
        out["dram_hz"] = numbers(raw["dram"])
    peaks = {m.group(1): int(m.group(3)) for m in re.finditer(r"^(\S+) +(\d+) +(\d+)$", raw.get("banda") or "", re.M)}
    if peaks:
        out["votes_kbps"] = {k: peaks[k] for k in ("ebi", "epss_l3_slave", "qns_llcc", "chm_apps", "qnm_gpu") if k in peaks}
    shares = {name: int(value) for name, value in re.findall(r"^(\S+) (\d+)$", raw.get("grupos") or "", re.M)}
    if shares:
        out["cpu_shares"] = shares
    if raw.get("interrupcoes"):
        out["interrupts"] = interrupts(raw["interrupcoes"])
    out["zones"] = {n: int(t) / 1000 for n, t in re.findall(r"^(\S+) (-?\d+)$", raw.get("termico") or "", re.M)}
    out["cooling"] = {n: [int(a), int(b)] for n, a, b in re.findall(r"^(\S+) (\d+) (\d+)$", raw.get("dissipadores") or "", re.M)}
    return out


def span(values, scale, unit):
    return f"{len(values)} pontos, {values[0] / scale:g} a {values[-1] / scale:g} {unit}" if values else "negado"


def table(m):
    """A matriz de capacidade, com o que este aparelho respondeu."""
    rows = [("Domínio", "Quem escolhe", "Pontos neste aparelho", "Pedido", "Medido", "Teto")]
    for n, name in (("0", "CPU pequenos"), ("4", "CPU grandes"), ("7", "CPU Prime")):
        c = m["cpu"].get(n, {})
        boost = f", mais {'/'.join(str(b // 1000) for b in c['boost_khz'])} de boost" if c.get("boost_khz") else ""
        rows.append((name, "LUT do EPSS, gravada pela Qualcomm", span(c.get("khz", []), 1000, "MHz") + boost, f"{(c.get('requested_khz') or 0) // 1000 or '-'} MHz",
                     f"{(c.get('hardware_khz') or 0) // 1000 or '-'} MHz (domain_state)", f"{(c.get('limit_khz') or 0) // 1000 or '-'} MHz"))  # fmt: skip
    votes = m.get("votes_kbps", {})
    rows.append(("Cache L3", "LUT do EPSS, pela banda pedida", "a LUT não aparece no sysfs", f"{votes.get('epss_l3_slave', '-')} kB/s", "sem contador", "último ponto da LUT"))
    rows.append(("LLCC e DDR", "RPMh, no maior pedido de todos os clientes", span(sorted(m.get("dram_hz", [])), 1e6, "MHz"), f"{votes.get('ebi', '-')} kB/s",
                 "tools/mem_probe.c, pela latência", "maior frequência treinada pelo bootloader"))  # fmt: skip
    g = m.get("gpu", {})
    turbo = [p["hz"] / 1e6 for p in g.get("points", []) if p["turbo"]]
    rows.append(("GPU", "firmware da GMU, da tabela que o kernel envia", span(g.get("hz", []), 1e6, "MHz") + (f", {turbo[0]:g} só no laboratório" if turbo else ""),
                 f"{(g.get('current_hz') or 0) / 1e6 or '-'} MHz", "coluna gpu_real do tools/bench_sustained.py: cur_freq só repete o pedido", f"{(g.get('limit_hz') or 0) / 1e6 or '-'} MHz"))  # fmt: skip
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0]), *("| " + " | ".join(map(str, r)) + " |" for r in rows[1:])]
    if m.get("levels"):
        out += ["", *(f"- Níveis de tensão de {k}.lvl: {', '.join(map(str, v))}" for k, v in m["levels"].items())]
    shares, irqs = m.get("cpu_shares", {}), m.get("interrupts", {})
    if shares:
        same = shares.get("background", 0) >= shares.get("top-app", 0)
        out += ["", f"- Peso dos grupos de CPU: {', '.join(f'{k} {v}' for k, v in shares.items())}." + (" O fundo pesa tanto quanto o app da tela: veja o grupo cpu-shares." if same else "")]
    if irqs:
        out += ["", "- Interrupções que caem no núcleo 0: " + ", ".join(f"{k} {100 * v[0] / sum(v):.0f}%" for k, v in irqs.items()) + "."]
    if m["denied"]:
        out += ["", f"Negado ou ausente: {', '.join(m['denied'])}."]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alias", help="apelido do aparelho, nunca o número de série")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--md", type=Path)
    ap.add_argument("--adb", default="adb")
    ap.add_argument("--serial")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--list", action="store_true", help="mostra os comandos e sai")
    args = ap.parse_args()
    if args.list:
        print("\n".join(f"{k:12} {v}" for k, v in READS.items()))
        return 0
    if not args.alias or not good_alias(args.alias) or not args.out:
        ap.error("--alias (que não pareça número de série) e --out são obrigatórios")
    adb = Adb(args.adb, pick(args.adb, args.serial)[0])
    model, raw = confirm(adb, args.yes, "ler"), {}
    for name, command in READS.items():
        code, out, late = adb.run(["shell", command], 20)
        text = out.decode("utf-8", "replace")
        raw[name] = None if late or code != 0 or not text.strip() or "ermission denied" in text else text
    data = {"schema": 1, "device_alias": args.alias, "model": model, **parse(raw)}
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    text = f"# Mapa do SoC, aparelho {args.alias}\n\n" + table(data)
    if args.md:
        args.md.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
