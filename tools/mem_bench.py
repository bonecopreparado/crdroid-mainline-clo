#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Roda a sonda de memória no r8q e compara duas builds ou dois ajustes, nível por nível.

    tools/mem_bench.py run --alias r8q-a --name referencia --out ~/r8q-memoria
    tools/mem_bench.py run --alias r8q-a --name teto-1804 --limit 4:1804800 --limit 7:1804800 --out ~/r8q-memoria
    tools/mem_bench.py report ~/r8q-memoria/teto-1804.json --base ~/r8q-memoria/referencia.json

`run` compila tools/mem_probe.c, mede a latência em um núcleo de cada tipo e a banda com um, quatro
e oito núcleos. Leva perto de quatro minutos, com a tela ligada e sem outro app. Não precisa de root,
a não ser com --limit, que baixa o teto de um cluster e devolve o valor no fim. Teto acima do
atual é recusado: isto mede, não faz overclock.

Se a soma de uma medida não bater, a coleta para ali e sai com código 4. Volte o perfil antes de
qualquer outra coisa.

`report` junta tudo em Markdown. A coluna de cada nível usa um tamanho que cabe só nele. Com --base,
uma diferença só conta se passar de 3% e do espalhamento das próprias repetições.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import inside_git  # noqa: E402
from bench import good_alias  # noqa: E402
from collect_logs import Adb, confirm, pick  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REMOTE = "/data/local/tmp/r8q-mem-probe"
SIZES = [2**n for n in range(4, 18)]  # 16 KiB a 128 MiB
BANDWIDTH = {"pequeno": "0", "grande": "4", "prime": "7", "quatro-grandes": "4,5,6,7", "todos": "0,1,2,3,4,5,6,7"}
CORES = {0: "Cortex-A55", 4: "Cortex-A77", 7: "Cortex-A77 Prime"}
# Tamanhos que cabem em um nível e não no anterior: L1 64 KiB, L2 128 a 512 KiB, L3 4 MiB, LLCC 3 MiB.
LEVELS = (("L1", 16), ("L2", 128), ("L3", 2048), ("L3 e LLCC", 8192), ("DRAM", 131072))
LIMIT = "/sys/devices/system/cpu/cpufreq/policy{}/scaling_max_freq"
WORTH = 0.03


class Failed(Exception):
    pass


def parse(text):
    """Linhas da sonda, com os nomes das colunas que ela mesma imprime."""
    head, columns, rows = {}, {}, []
    for line in text.splitlines():
        kind, _, rest = line.partition(" ")
        if kind == "H":
            key, _, value = rest.partition(" ")
            head[key] = value
        elif kind == "C":
            name, *cols = rest.split()
            columns[name] = cols
        elif kind in columns:
            values = rest.split()
            if len(values) != len(columns[kind]):
                raise Failed(f"linha incompleta da sonda: {line}")
            rows.append({"kind": kind, **{c: v if re.search(r"[a-zA-Z]", v) else float(v) for c, v in zip(columns[kind], values)}})
    return head, rows


class Phone:
    def __init__(self, adb):
        self.adb = adb

    def shell(self, command, timeout=30):
        code, out, late = self.adb.run(["shell", command], timeout)
        if late:
            raise Failed(f"o aparelho não respondeu em {timeout} s: {command}")
        return code, out.decode("utf-8", "replace").strip()

    def number(self, path):
        code, out = self.shell(f"cat {path}")
        return int(out) if code == 0 and out.isdigit() else None

    def limit(self, policy, khz):
        code, out = self.shell(f"echo {khz} > {LIMIT.format(policy)}")
        if code or self.number(LIMIT.format(policy)) != khz:
            raise Failed(f"policy{policy} não aceitou {khz} kHz: {out or 'o valor lido é outro'}. Isso pede shell root.")


def ladder(args):
    """As chamadas da sonda, em ordem fixa. A primeira aquece e não conta."""
    sizes = ",".join(map(str, SIZES))
    yield "aquecimento", "latency --cpu 7 --sizes 65536 --repeat 1"
    for cpu in CORES:
        for pages in ("4k", "thp"):
            yield f"latencia-{cpu}-{pages}", f"latency --cpu {cpu} --sizes {sizes} --pages {pages} --repeat {args.repeat}"
    for name, cpus in BANDWIDTH.items():
        yield f"banda-{name}", f"bandwidth --cpus {cpus} --sizes 128,2048,65536 --pages thp --repeat {args.repeat}"


def run(args):
    if not good_alias(args.alias) or not re.fullmatch(r"[a-z0-9-]{1,30}", args.name):
        raise Failed("--alias e --name levam só letras minúsculas, números e hífen, e o apelido não pode parecer um número de série")
    target = args.out / f"{args.name}.json"
    if target.exists():
        raise Failed(f"{target} já existe")
    if inside_git(args.out):
        raise Failed("a pasta fica dentro de um repositório Git. Use outra")
    adb = Adb(args.adb, pick(args.adb, args.serial)[0])
    phone = Phone(adb)
    model, before, rows, state = confirm(adb, args.yes, "medir a memória"), {}, [], "completo"
    with tempfile.TemporaryDirectory(prefix="r8q-mem-") as tmp:
        binary = Path(tmp) / "mem_probe"
        subprocess.run([args.cc, "-O2", "-static", "-Wall", "-o", binary, ROOT / "tools/mem_probe.c", "-lpthread"], check=True)
        for command in (["push", str(binary), REMOTE], ["shell", f"chmod 755 {REMOTE}"]):
            code, out, late = adb.run(command, 60)
            if late or code:
                raise Failed(f"adb {command[0]}: {out.decode(errors='replace')[-200:]}")
    try:
        for policy, khz in args.limit:
            now = phone.number(LIMIT.format(policy))
            if now is None or khz > now:
                raise Failed(f"o teto da policy{policy} é {now} kHz. --limit só baixa")
            before[policy] = now
            phone.limit(policy, khz)
        head = {}
        for name, command in ladder(args):
            _, status = phone.shell("dumpsys thermalservice | grep -m1 'Thermal Status'")
            if re.search(r"Status: [3-6]", status):
                state = "parou por calor"
                break
            code, out = phone.shell(f"{REMOTE} {command}", 240)
            found, measured = parse(out)
            head |= found
            if name != "aquecimento":
                rows += [{"step": name, **r} for r in measured]
            if code == 4:
                state = "soma errada"
                break
            if code:
                raise Failed(f"a sonda parou em {name} com {code}: {out[-200:]}")
            print(f"{name}: {len(measured)} medidas")
    finally:
        failed = []
        for policy, khz in before.items():
            try:
                phone.limit(policy, khz)
            except Failed as e:
                failed.append(str(e))
        phone.shell(f"rm -f {REMOTE}")
        if failed:
            print("AVISO o teto não voltou. Reinicie o aparelho: ele não fica gravado.\n" + "\n".join(failed), file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    data = {"schema": 1, "device_alias": args.alias, "model": model, "name": args.name, "state": state, "limits": {str(p): k for p, k in args.limit}, "probe": head, "rows": rows}
    target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{state}: {target}")
    if state == "soma errada":
        print("FALHA a memória devolveu um valor diferente do que foi escrito. Pare o teste e volte o perfil agora.", file=sys.stderr)
        return 4
    return 0 if state == "completo" else 1


def latencies(data):
    return {(int(r["cpu"]), r["step"].rsplit("-", 1)[1], int(r["kib"])): r for r in data["rows"] if r["kind"] == "L"}


def compare(new, old):
    """Texto da diferença. Só conta o que passa de 3% e do espalhamento das repetições."""
    change = new[0] / old[0] - 1
    spread = max(abs(m - b) / b for m, b in (new, old))
    return f"{new[0]:.1f} ({change:+.1%}{'' if abs(change) > max(WORTH, spread) else ', no ruído'})".replace(".", ",")


def report(args):
    data = json.loads(args.result.read_text(encoding="utf-8"))
    base = json.loads(args.base.read_text(encoding="utf-8")) if args.base else None
    if base and base["device_alias"] != data["device_alias"]:
        raise Failed("as duas coletas são de aparelhos diferentes")
    new, old = latencies(data), latencies(base) if base else {}
    out = [f"# Memória, aparelho {data['device_alias']}: {data['name']}" + (f" contra {base['name']}" if base else ""), "",
           f"Estado: {data['state']}. Kernel {data['probe'].get('kernel', '?')}. Latência em ns por acesso, mediana. Dados colhidos por tools/mem_probe.c.", ""]  # fmt: skip
    for pages, title in (("thp", "Páginas de 2 MiB, sem o custo da TLB"), ("4k", "Páginas de 4 KiB, com o custo da TLB")):
        out += [f"## {title}", "", "| Núcleo | " + " | ".join(n for n, _ in LEVELS) + " | Relógio medido |", "|---|" + "---:|" * (len(LEVELS) + 1)]
        for cpu, core in CORES.items():
            cells = []
            for _, kib in LEVELS:
                r, b = new.get((cpu, pages, kib)), old.get((cpu, pages, kib))
                if not r:
                    cells.append("-")
                elif b:
                    cells.append(compare((r["ns_mediana"], r["ns_melhor"]), (b["ns_mediana"], b["ns_melhor"])))
                else:
                    cells.append(f"{r['ns_mediana']:.1f}".replace(".", ","))
            clocks = [r["mhz_depois"] for (c, p, _), r in new.items() if (c, p) == (cpu, pages)]
            out.append(f"| CPU {cpu}, {core} | " + " | ".join(cells) + f" | {f'{min(clocks):.0f} a {max(clocks):.0f} MHz' if clocks else '-'} |")
        out.append("")
    out += ["## Banda, em MB/s", "", "| Núcleos | KiB por núcleo | Leitura | Escrita | Cópia |", "|---|---:|---:|---:|---:|"]
    cells = {(r["step"], int(r["kib_por_cpu"]), r["operacao"]): r for r in data["rows"] if r["kind"] == "B"}
    past = {(r["step"], int(r["kib_por_cpu"]), r["operacao"]): r for r in base["rows"] if r["kind"] == "B"} if base else {}
    for step, kib in dict.fromkeys(k[:2] for k in cells):
        line = []
        for op in ("leitura", "escrita", "copia"):
            r, b = cells[step, kib, op], past.get((step, kib, op))
            line.append(compare((r["mbs_mediana"], r["mbs_melhor"]), (b["mbs_mediana"], b["mbs_melhor"])) if b else f"{r['mbs_mediana']:.0f}")
        out.append(f"| {step.removeprefix('banda-')} | {kib} | " + " | ".join(line) + " |")
    noisy = [r for r in data["rows"] if r["faltas"] > 10 or r["trocas"] > 50]
    small = [r for r in data["rows"] if r["kind"] == "L" and r["step"].endswith("thp") and r["kib"] >= 4096 and r["paginas_grandes_kib"] < r["kib"] / 2]
    out += ["", f"Medidas com falta de página ou muita troca de contexto: {len(noisy)} de {len(data['rows'])}. Sem as páginas grandes pedidas: {len(small)}."]
    text = "\n".join(out) + "\n"
    if args.md:
        args.md.write_text(text, encoding="utf-8")
    print(text)
    return 0 if data["state"] == "completo" else 1


def policy_limit(text):
    m = re.fullmatch(r"([047]):(\d{6,7})", text)
    if not m:
        raise argparse.ArgumentTypeError("use POLICY:KHZ, por exemplo 7:1804800")
    return int(m[1]), int(m[2])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--alias", required=True)
    r.add_argument("--name", required=True, help="nome desta coleta: a build ou o ajuste")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--limit", action="append", type=policy_limit, default=[], metavar="POLICY:KHZ")
    r.add_argument("--repeat", type=int, default=7)
    r.add_argument("--adb", default="adb")
    r.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    r.add_argument("--serial")
    r.add_argument("--yes", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("result", type=Path)
    p.add_argument("--base", type=Path)
    p.add_argument("--md", type=Path)
    args = ap.parse_args()
    try:
        return run(args) if args.cmd == "run" else report(args)
    except (Failed, OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
