#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Inventário das frequências da GPU e exame de um ponto novo, camada por camada.

    tools/gpu_opp.py inventory --source <kernel> --dtb sm8250-samsung-r8q.dtb --unit r8q-a.json
    tools/gpu_opp.py check --source <kernel> --unit r8q-a.json --mhz 900 --level TURBO_L1
    tools/gpu_opp.py check --source <kernel> --unit r8q-a.json --known

`inventory` cruza três níveis: o que o DTS escreve, o que ficou no DTB e o que o driver aceitou no
aparelho (o --unit vem de tools/soc_map.py). Uma frequência só existe naquele telefone se estiver nos
três. Diz também a classe do chip e por que cada ponto ficou de fora.

`check` não muda nada e não autoriza nada. Um ponto só vira candidato a teste físico se a Qualcomm
documentou o par de frequência e tensão, se o RPMh daquele aparelho conhece o nível e se ele cabe nas
tabelas do TrustZone e da GMU. Nunca sugere tensão. --known examina os pontos que a comunidade cita.

Saída de check: 0 candidato, 1 bloqueado, 3 falta medir, 2 entrada inválida.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fdt  # noqa: E402

DTSI, DTS = "arch/arm64/boot/dts/qcom/sm8250.dtsi", "arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dts"
LEVELS = "include/dt-bindings/power/qcom,rpmhpd.h"
TABLE = "/soc@0/gpu@3d00000/opp-table"
TZ_SLOTS, GMU_SLOTS = 10, 15  # adreno_tz_start() no r8q; gpu_freqs[16] em a6xx_gmu.h, menos a entrada desligada
CATALOG, CHIP = "drivers/gpu/drm/msm/adreno/a6xx_catalog.c", "0x06050002"
CLASSES = range(4)  # bits de opp-supported-hw
# Os pares de frequência e tensão da Qualcomm para a A650, em kona-v2-gpu.dtsi. São os mesmos nos kernels da
# Samsung, da OnePlus e da Xiaomi. Só isto conta como prova: um ponto não se documenta por estar no DTS.
VENDOR = {305_000_000: "LOW_SVS", 400_000_000: "SVS", 441_600_000: "SVS_L0", 490_000_000: "SVS_L1", 525_000_000: "SVS_L2", 587_000_000: "NOM", 670_000_000: "NOM_L1"}
VENDOR_FUSES = range(5)  # qcom,speed-bin nas tabelas da Samsung, da OnePlus e da Xiaomi
# O que existe além da tabela da Qualcomm, com o tipo de prova. Nada disto foi medido em um r8q com 7.4.
KNOWN = (
    (680, "SVS_L1", "configurado: fork da Vanadium antes do patch 0003, f2a772e55741"),
    (840, "TURBO_L1", "configurado: kernel 4.19 da notkernel-oss para o r8q, com KGSL e nível 278, abaixo do 320 que a Qualcomm usa em 670 MHz"),
    (862, "TURBO_L1", "configurado: o mesmo kernel, em três commits, com nível 280"),
    (896, "TURBO_L1", "encontrado apenas em relato: 4PDA, página que não abriu daqui"),
    (900, "TURBO_L1", "não encontrado em nenhum código"),
    (905, "TURBO_L1", "configurado: ROCKNIX, com este driver, em consoles portáteis com SM8250. O nível é o mesmo de 725 a 925 MHz"),
    (925, "TURBO_L1", "configurado: ROCKNIX, idem"),
)


class Invalid(ValueError):
    pass


def level_names(kernel):
    text = (kernel / LEVELS).read_text(encoding="utf-8")
    return {name: int(value) for name, value in re.findall(r"#define RPMH_REGULATOR_LEVEL_(\w+)\s+(\d+)", text)}


def fuses(kernel):
    """{fusível: classe}, da lista do driver. A ordem não é direta: ele troca 2 e 3."""
    text = (kernel / CATALOG).read_text(encoding="utf-8")
    entry = text[text.index(CHIP) :]
    pairs = re.search(r"ADRENO_SPEEDBINS\((.*?)\n\s*\),", entry, re.S).group(1)
    return {int(a): int(b) for a, b in re.findall(r"\{\s*(\d+),\s*(\d+)\s*\}", pairs)}


def bodies(text, header):
    """O conteúdo de cada bloco que começa com este cabeçalho, com as chaves fechadas direito."""
    for m in re.finditer(header + r"\s*\{", text):
        depth, i = 1, m.end()
        while depth and i < len(text):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        yield text[m.end() : i - 1]


def from_source(kernel):
    """{nome do nó: ponto} depois das mudanças que o DTS do aparelho faz no do SoC."""
    points, names = {}, level_names(kernel)
    base = re.sub(r"/\*.*?\*/", "", (kernel / DTSI).read_text(encoding="utf-8"), flags=re.S)
    own = re.sub(r"/\*.*?\*/", "", (kernel / DTS).read_text(encoding="utf-8"), flags=re.S)
    tables = [*bodies(base, r"gpu_opp_table: opp-table"), *bodies(own, r"&gpu_opp_table")]
    if not tables:
        raise Invalid("não achei gpu_opp_table no DTS")
    for table in tables:
        for name in re.findall(r"/delete-node/\s+(opp-[\d-]+);", table):
            points.pop(name, None)
        for name in re.findall(r"^\s*(opp-[\d-]+)\s*\{", table, re.M):
            node = next(bodies(table, r"\b" + re.escape(name)))
            p = points.setdefault(name, {"turbo": False})
            for key, pattern in (("hz", r"opp-hz = /bits/ 64 <(\d+)>"), ("level", r"opp-level = <RPMH_REGULATOR_LEVEL_(\w+)>"), ("kbps", r"opp-peak-kBps = <(\d+)>"),
                                 ("busy_kbps", r"qcom,opp-busy-peak-kBps = <(\d+)>"), ("mask", r"opp-supported-hw = <(\w+)>"), ("acd", r"qcom,opp-acd-level = <(\w+)>")):  # fmt: skip
                if found := re.search(pattern, node):
                    p[key] = found.group(1) if key == "level" else int(found.group(1), 0)
            p["turbo"] |= bool(re.search(r"^\s*turbo-mode;", node, re.M))
    for name, p in points.items():
        if not {"hz", "level", "mask"} <= p.keys():
            raise Invalid(f"{name} não tem frequência, nível ou máscara")
        p["volt"] = names[p["level"]]
    return points


def from_dtb(raw):
    node = fdt.parse(raw).find(TABLE)
    if node is None:
        raise Invalid(f"o DTB não tem {TABLE}")
    out = {}
    for c in node.children:
        one = lambda prop: (c.u32(prop) or [None])[-1]  # noqa: B023, E731
        hz = c.u32("opp-hz")
        out[c.name] = {"hz": hz[0] << 32 | hz[1], "volt": one("opp-level"), "kbps": one("opp-peak-kBps"), "busy_kbps": one("qcom,opp-busy-peak-kBps"),
                       "mask": one("opp-supported-hw"), "acd": one("qcom,opp-acd-level"), "turbo": "turbo-mode" in c.props}  # fmt: skip
    return out


def classes(points):
    """Frequências normais de cada classe, pelo índice do driver."""
    return {i: sorted(p["hz"] for p in points.values() if p["mask"] >> i & 1 and not p["turbo"]) for i in CLASSES}


def class_of(points, unit):
    """Índices compatíveis com o que o driver ofereceu. Duas classes têm a mesma lista."""
    normal = sorted(p["hz"] for p in unit["gpu"].get("points", []) if not p["turbo"]) or unit["gpu"]["hz"]
    found = [i for i, hz in classes(points).items() if hz == normal]
    if not found:
        raise Invalid(f"as frequências do aparelho não batem com nenhuma classe: {normal}")
    return found


def inventory(source, dtb, unit):
    rows, own = [], class_of(source, unit) if unit and unit.get("gpu") else []
    live = {p["hz"]: p for p in unit["gpu"].get("points", [])} if own else {}
    limit = unit["gpu"].get("limit_hz") if own else None
    for name in sorted(source.keys() | (dtb or {}).keys(), key=lambda n: ((source.get(n) or dtb[n])["hz"], n)):
        s, d = source.get(name), (dtb or {}).get(name)
        p, why = s or d, []
        if dtb is not None and not d:
            why.append("está no DTS e não entrou no DTB")
        if not s:
            why.append("está no DTB e não no DTS: são de árvores diferentes")
        if s and d and any(s.get(k) != d.get(k) for k in ("hz", "volt", "kbps", "busy_kbps", "mask", "acd", "turbo")):
            why.append("o DTB tem outros valores")
        if own and not any(p["mask"] >> i & 1 for i in own):
            why.append("outra classe de chip")
        elif own and p["hz"] not in live and live:
            why.append("o driver não aceitou")
        elif p["turbo"]:
            why.append("bloqueado até escrever 1 em turbo")
        elif limit and p["hz"] > limit:
            why.append(f"acima do limite atual, {limit // 10**6} MHz")
        rows.append({"name": name, **p, "in_source": bool(s), "in_dtb": bool(d) if dtb is not None else None,
                     "live": p["hz"] in (live or unit["gpu"]["hz"]) if own else None, "why": "; ".join(why)})  # fmt: skip
    return rows, own


def show_inventory(source, rows, own, burned):
    yes = {True: "sim", False: "não", None: "?"}
    out = ["| Hz | Nível | Banda kB/s | Banda saturada kB/s | Máscara | DTS | DTB | Aparelho | Observação |", "|---:|---|---:|---:|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['hz']} | {r.get('level', r['volt'])} | {r.get('kbps') or '-'} | {r.get('busy_kbps') or '-'} | {r['mask']:#x} | {yes[r['in_source']]} | {yes[r['in_dtb']]} | "
                   f"{yes[r['live']]} | {r['why'] or '-'} |")  # fmt: skip
    out += ["", "Teto por classe, sem os pontos de laboratório:"]
    out += [f"- máscara {1 << i:#x}, fusível {' ou '.join(str(f) for f, c in burned.items() if c == i) or 'nenhum'}: {hz[-1] // 10**6} MHz" + (" ← este aparelho" + (", ou a outra de mesma lista" if len(own) > 1 else "") if i in own else "")
            for i, hz in classes(source).items() if hz]  # fmt: skip
    out += [f"- fusível {f}: o driver não conhece e usa a máscara 0x1, com {classes(source)[0][-1] // 10**6} MHz. A Samsung dá 670 MHz ao fusível 4"
            for f in VENDOR_FUSES if f not in burned]  # fmt: skip
    if not own:
        out.append("- a classe deste aparelho só sai com --unit, de tools/soc_map.py")
    return "\n".join(out)


def examine(source, unit, mhz, level, names):
    """[(camada, estado, explicação)]. Estado: ok, bloqueia ou falta."""
    if level not in names:
        raise Invalid(f"nível desconhecido: {level}")
    hz, volt = mhz * 10**6, names[level]
    own = class_of(source, unit) if unit and unit.get("gpu") else []
    out = []
    if VENDOR.get(hz) == level:
        rated = [i for i in CLASSES if any(p["hz"] == hz and p["mask"] >> i & 1 and not p["turbo"] for p in source.values())]
        mine = [i for i in own if i in rated]
        out.append(("par de frequência e tensão", "ok", f"a Qualcomm usa {mhz} MHz em {level} nas máscaras {', '.join(f'{1 << i:#x}' for i in rated)}"
                    + ("" if not own else ", e a deste chip é uma delas" if mine else ". Neste chip é overclock")))  # fmt: skip
    elif hz in VENDOR:
        out.append(("par de frequência e tensão", "bloqueia", f"{mhz} MHz está documentado em {VENDOR[hz]}, não em {level}"))
    else:
        out.append(("par de frequência e tensão", "bloqueia", f"ninguém documentou a tensão de {mhz} MHz. A tabela da Qualcomm para a A650 termina em {max(VENDOR) // 10**6} MHz, e escolher um nível seria chute"))
    levels = (unit or {}).get("levels", {}).get("gfx")
    if levels is None:
        out.append(("nível de tensão neste aparelho", "falta", "leia gfx.lvl com tools/soc_map.py. É a lista que a6xx_gmu_rpmh_arc_index() consulta"))
    elif volt > max(levels):
        out.append(("nível de tensão neste aparelho", "bloqueia", f"gfx.lvl termina em {max(levels)} e {level} é {volt}: a6xx_gmu_rpmh_arc_index() escreve "
                    f"\"Level {volt} not found in the RPMh list\""))  # fmt: skip
    else:
        out.append(("nível de tensão neste aparelho", "ok", f"gfx.lvl tem {min(v for v in levels if v >= volt)}"))
    index = own[0] if own else 0
    count = len({p["hz"] for p in source.values() if p["mask"] >> index & 1} | {hz})
    room = count <= TZ_SLOTS
    out.append(("vagas no TrustZone e na GMU", "ok" if room else "bloqueia", f"{count} pontos. adreno_tz_start() aceita {TZ_SLOTS} no r8q e a GMU {GMU_SLOTS}"
                + ("" if room else ". Acima disso o driver cai no simple_ondemand")))  # fmt: skip
    out.append(("relógio da GPU", "falta", "quem programa o PLL é o firmware da GMU, e cur_freq só repete o pedido. Compare com a coluna gpu_real do tools/bench_sustained.py, que vem do contador de ciclos"))
    out.append(("calor", "falta", "meça antes se este aparelho sustenta o ponto atual com tools/bench_sustained.py. O kernel reduz o relógio com a GPU a 85 °C"))
    return out


def verdict(layers):
    states = [s for _, s, _ in layers]
    if "bloqueia" in states:
        return "bloqueado", 1
    # Relógio e calor nunca fecham sem o aparelho: o que falta aqui é o resto.
    return ("falta medir", 3) if "falta" in states[:3] else ("candidato a teste físico, um por vez e com volta automática", 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inventory", "check"):
        s = sub.add_parser(name)
        s.add_argument("--source", type=Path, required=True, help="árvore do kernel com a série aplicada")
        s.add_argument("--unit", type=Path, help="saída de tools/soc_map.py")
        s.add_argument("--json", type=Path)
    sub.choices["inventory"].add_argument("--dtb", type=Path)
    sub.choices["check"].add_argument("--mhz", type=int)
    sub.choices["check"].add_argument("--level", help="nome do nível de tensão, por exemplo NOM_L1")
    sub.choices["check"].add_argument("--known", action="store_true", help="examina os pontos que a comunidade cita")
    args = ap.parse_args()
    try:
        source, unit = from_source(args.source), json.loads(args.unit.read_text(encoding="utf-8")) if args.unit else None
        if args.cmd == "inventory":
            rows, own = inventory(source, from_dtb(args.dtb.read_bytes()) if args.dtb else None, unit)
            print(show_inventory(source, rows, own, fuses(args.source)))
            result, code = {"points": rows, "class_masks": [1 << i for i in own]}, 1 if any("outros valores" in r["why"] or "não entrou" in r["why"] for r in rows) else 0
        elif args.known:
            result, code = [], 1
            print("| MHz | Prova que existe | Veredito para este aparelho | O que impede |\n|---:|---|---|---|")
            for mhz, level, proof in KNOWN:
                layers = examine(source, unit, mhz, level, level_names(args.source))
                state = verdict(layers)[0]
                print(f"| {mhz} | {proof} | {state} | {next((w for _, s, w in layers if s == 'bloqueia'), '-')} |")
                result.append({"mhz": mhz, "proof": proof, "verdict": state, "layers": layers})
        else:
            if not args.mhz or not args.level:
                ap.error("check pede --mhz e --level, ou --known")
            layers = examine(source, unit, args.mhz, args.level, level_names(args.source))
            state, code = verdict(layers)
            for name, s, why in layers:
                print(f"{s:9} {name}: {why}")
            print(f"\n{args.mhz} MHz em {args.level}: {state}")
            result = {"mhz": args.mhz, "level": args.level, "verdict": state, "layers": layers}
    except (Invalid, fdt.FdtError, OSError, KeyError, ValueError) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2
    if args.json:
        args.json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
