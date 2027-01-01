#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Liga a CPU do SM8250 em uma VM e compara políticas de escalonamento.

Os oito núcleos, as capacidades e as tabelas de frequência e banda vêm do DTB do r8q. Os drivers
de cpufreq (EPSS) e de cache L3 são os do kernel compilado e escrevem em registradores que ficam
na RAM da VM. Com isso o schedutil, o modelo de energia e o EAS ficam ativos, como no aparelho.

O QEMU roda com -icount: o relógio da VM conta instruções. As medidas saem iguais a cada rodada
e servem para comparar a política de dois kernels. Não medem cache, memória, frequência real,
consumo nem FPS do telefone, e não valem como resultado de desempenho dele.

Partes, cada uma em uma VM:
  politica      domínios, fatia, colocação pelo modelo de energia e cenas com a CPU disputada
  concorrencia  serviço do Binder em núcleo disputado, lock com herança, áudio em tempo real,
                fork e exec, e as mesmas cenas com os grupos de CPU do Android
  mutex         a interface espera um mutex do kernel que está com uma tarefa de fundo, e uma
                disputa por mutex em que os núcleos saem e voltam
  binder        herança de prioridade caso a caso, e a mesma disputa. Roda sem -icount, com os
                núcleos em paralelo, porque procura corridas. Só vale como aprovado ou reprovado
  frequencia*   subida da CPU, toque e rolagem, com cada ajuste

Uma rodada só engana: o sistema é caótico. --append r8qvm.rodadas=18 triplica as das cenas.

Exemplo:
  run_cpu.py --kernel-out out-vm --dtb out/arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb
"""

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile

import run_vm
from run_vm import HERE, build_module, cpio, run

sys.path.insert(0, str(HERE.parents[1] / "tools"))
import fdt  # noqa: E402

XO, GPLL0, SOC_AT, PAGE = 19_200_000, 600_000_000, 0x9FA00000, 0x1000
LUT_FREQ, LUT_VOLT, DCVS = 0x100, 0x200, 0xB0
# Um ajuste que o kernel não tem sai em um segundo, sem medida.
TUNINGS = ("", "-pelt16", "-pelt8", "-rampa32", "-rampa16", "-rampa8", "-piso30", "-piso60", "-rampa16-piso30")
PARTS = ("politica", "concorrencia", "mutex", "binder", *(f"frequencia{t}" for t in TUNINGS))
DOMAINS = {0: (0, 1, 2, 3), 1: (4, 5, 6), 2: (7,)}
# Pontos que o hardware tem e o DTS do r8q tira dos núcleos pequenos.
HIDDEN = {0: (300_000_000, 403_200_000, 518_400_000)}
# Teto da LUT do Snapdragon 865. O DTS também descreve o 865+, que chega a 3091,2 MHz.
CEILING = {0: 1_804_800_000, 1: 2_419_200_000, 2: 2_841_600_000}


def be(raw, size=4):
    return [int.from_bytes(raw[i : i + size], "big") for i in range(0, len(raw), size)]


def phone_cpus(phone):
    """Tabelas de frequência e dados de cada núcleo, como estão no DTB do aparelho."""
    handles, cpus, tables = fdt.phandles(phone), [], {}
    nodes = [n for n in phone.find("/cpus").children if n.name.startswith("cpu@")]
    for index, node in enumerate(sorted(nodes, key=lambda n: be(n.props["reg"])[-1])):
        table = handles[be(node.props["operating-points-v2"])[0]]
        domain = be(node.props["qcom,freq-domain"])[1]
        cpus.append({
            "index": index, "domain": domain,
            "capacity": be(node.props["capacity-dmips-mhz"])[0],
            "power": be(node.props["dynamic-power-coefficient"])[0],
        })  # fmt: skip
        tables[domain] = sorted((be(o.props["opp-hz"], 8)[0], be(o.props["opp-peak-kBps"])) for o in table.children)
    return cpus, tables


def luts(tables):
    """Frequências que o hardware lista, em ordem: a L3 e cada domínio de CPU."""
    l3 = sorted({peak[1] * 1000 // 32 // XO * XO for table in tables.values() for _, peak in table})
    return l3, {d: sorted({*HIDDEN.get(d, ()), *(hz for hz, _ in table if hz <= CEILING[d])}) for d, table in tables.items()}


def registers(tables):
    """Conteúdo inicial dos registradores: página 0 é a L3, as outras são os três domínios."""
    raw = bytearray(PAGE * 4)
    l3, domains = luts(tables)

    def lut(page, freqs):
        struct.pack_into("<I", raw, page * PAGE, 1)
        struct.pack_into("<I", raw, page * PAGE + DCVS, 0)
        for i, hz in enumerate([*freqs, freqs[-1]]):
            entry = 0 if hz == GPLL0 // 2 else 1 << 30 | hz // XO
            struct.pack_into("<I", raw, page * PAGE + LUT_FREQ + i * 4, entry | 4 << 16)
            struct.pack_into("<I", raw, page * PAGE + LUT_VOLT + i * 4, 600 + i * 15)

    lut(0, l3)
    for domain, freqs in domains.items():
        lut(domain + 1, freqs)
    return bytes(raw)


def bandwidth(log, tables):
    """O voto que ficou é o que o DTB pede para as frequências em vigor?"""
    m = re.search(r"^BANDA voto (\d+) (\d+) (\d+) (\d+) (\d+)", log, re.M)
    if not m:
        return []
    *states, ddr, l3 = map(int, m.groups())
    rates, domains = luts(tables)
    peaks = [dict(tables[d])[domains[d][i]] for d, i in enumerate(states)]
    want_ddr, want_rate = max(p[0] for p in peaks), max(p[1] for p in peaks) * 1000 // 32
    want_l3 = next((i for i, hz in enumerate(rates) if hz >= want_rate), len(rates) - 1)
    mhz = "/".join(str(domains[d][i] // 1_000_000) for d, i in enumerate(states))
    detail = f"com {mhz} MHz, DDR {ddr} e L3 {l3}, esperado {want_ddr} e {want_l3}"
    return [{"name": "voto-de-banda-confere", "state": "PASS" if (ddr, l3) == (want_ddr, want_l3) else "FAIL", "detail": detail}]


def device_tree(tmp, cpus, tables, qemu_dtb):
    """O DTB do QEMU com a CPU do r8q por cima. O dtc junta os nós repetidos."""
    out = ["/ {", f"""
    reserved-memory {{ #address-cells = <2>; #size-cells = <2>; ranges;
        epss@{SOC_AT:x} {{ reg = <0 {SOC_AT:#x} 0 {PAGE * 4:#x}>; no-map; }}; }};
    xo_board: xo-board {{ compatible = "fixed-clock"; #clock-cells = <0>; clock-frequency = <{XO}>; }};
    gpll0: gpll0 {{ compatible = "fixed-clock"; #clock-cells = <0>; clock-frequency = <{GPLL0}>; }};
    ddr: fake-soc {{ compatible = "r8qvm,fake-soc"; #interconnect-cells = <1>; reg = <0 {SOC_AT:#x} 0 {PAGE * 4:#x}>; }};
    l3: interconnect@{SOC_AT:x} {{ compatible = "qcom,sm8250-epss-l3", "qcom,epss-l3"; #interconnect-cells = <1>;
        reg = <0 {SOC_AT:#x} 0 {PAGE:#x}>; clocks = <&xo_board>, <&gpll0>; clock-names = "xo", "alternate"; }};
    freq: cpufreq@{SOC_AT + PAGE:x} {{ compatible = "qcom,sm8250-cpufreq-epss", "qcom,cpufreq-epss";
        reg = {", ".join(f"<0 {SOC_AT + PAGE * (d + 1):#x} 0 {PAGE:#x}>" for d in DOMAINS)};
        reg-names = "freq-domain0", "freq-domain1", "freq-domain2"; #freq-domain-cells = <1>; #clock-cells = <1>;
        clocks = <&xo_board>, <&gpll0>; clock-names = "xo", "alternate"; }};"""]  # fmt: skip
    for domain, table in tables.items():
        points = "".join(f"opp-{hz} {{ opp-hz = /bits/ 64 <{hz}>; opp-peak-kBps = <{' '.join(map(str, peak))}>; }}; " for hz, peak in table)
        out.append(f'    opp{domain}: opp-table-{domain} {{ compatible = "operating-points-v2"; opp-shared; {points}}};')
    out.append("    cpus {")
    for c in cpus:
        out.append(
            f"        cpu@{c['index']} {{ capacity-dmips-mhz = <{c['capacity']}>; dynamic-power-coefficient = <{c['power']}>; "
            f"qcom,freq-domain = <&freq {c['domain']}>; clocks = <&freq {c['domain']}>; operating-points-v2 = <&opp{c['domain']}>; "
            f"interconnects = <&ddr 0 &ddr 1>, <&l3 0 &l3 1>; #cooling-cells = <2>; }};"
        )
    out += ["    };", "};"]
    source, dtb = tmp / "cpu.dts", tmp / "cpu.dtb"
    source.write_text(run(["dtc", "-q", "-I", "dtb", "-O", "dts", qemu_dtb]) + "\n".join(out) + "\n")
    run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb, source])
    return dtb


def parse(log):
    tests = [dict(zip(("name", "state", "detail"), m)) for m in re.findall(r"^TEST (\S+) (PASS|FAIL|SKIP) ?([^\r\n]*)", log, re.M)]
    values = {}
    for name, value, unit in re.findall(r"^MEDE (\S+) (-?[\d.]+) ([^\r\n]*)", log, re.M):
        values[name] = {"value": float(value), "unit": unit.strip()}
    for name, value in re.findall(r"^MEDE balanceamento (\S+)=(\d+)", log, re.M):
        values[f"balanceamento-{name}"] = {"value": float(value), "unit": "vezes"}
    if not any(t["name"] == "fim" for t in tests):
        tests.append({"name": "fim", "state": "FAIL", "detail": "a VM parou antes do fim"})
    bad = re.findall(r"^.*(?:CFI failure|BUG:|Oops|Kernel panic|WARNING: |rcu: INFO).*$", log, re.M)
    tests.append({"name": "sem-oops", "state": "FAIL" if bad else "PASS", "detail": "; ".join(b.strip() for b in bad[:3]) or "nenhum"})
    return tests, values


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--kernel-out", type=pathlib.Path, required=True, help="saída do Kbuild com Image e Module.symvers")
    ap.add_argument("--dtb", type=pathlib.Path, help="DTB do r8q; o padrão é o da própria saída")
    ap.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    ap.add_argument("--append", default="", help="parâmetros a mais na cmdline")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--part", action="append", choices=PARTS, help="só estas partes; o padrão é todas")
    ap.add_argument("--log", type=pathlib.Path)
    ap.add_argument("--json", type=pathlib.Path)
    args = ap.parse_args()
    source = args.dtb or args.kernel_out / "arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb"
    if not source.exists():
        ap.error(f"falta o DTB do r8q: {source}")
    cpus, tables = phone_cpus(fdt.parse(source.read_bytes()))
    with tempfile.TemporaryDirectory(prefix="r8q-cpu-") as d:
        tmp = pathlib.Path(d)
        init = tmp / "init"
        run([args.cc, "-O1", "-static", "-Wall", "-o", init, HERE / "cpu.c", "-lpthread"])
        soc = build_module(tmp, args, "cpu") / "fake_soc.ko"
        initramfs, regs, base = tmp / "initramfs.cpio", tmp / "epss.bin", tmp / "qemu.dtb"
        initramfs.write_bytes(cpio([("mod", 0o40755, b""), ("dev", 0o40755, b""), ("init", 0o100755, init.read_bytes()),
                                    ("mod/fake_soc.ko", 0o100644, soc.read_bytes())]))  # fmt: skip
        regs.write_bytes(registers(tables))
        qemu = ["qemu-system-aarch64", "-cpu", "cortex-a76", "-smp", "8", "-m", "2048", "-nographic", "-nic", "none", "-no-reboot"]
        run([*qemu, "-M", f"{run_vm.MACHINE},dumpdtb={base}"])
        dtb = device_tree(tmp, cpus, tables, base)
        base_line = f"console=ttyAMA0 loglevel=4 printk.devkmsg=on log_buf_len=4M rdinit=/init sched_verbose cpuidle.governor=teo rcupdate.rcu_expedited=1 {args.append}"

        def boot(part):
            cmd = [*qemu, "-M", run_vm.MACHINE, "-kernel", args.kernel_out.resolve() / "arch/arm64/boot/Image", "-initrd", initramfs,
                   "-dtb", dtb, "-append", f"{base_line.strip()} r8qvm.parte={part}", "-seed", "1",
                   "-device", f"loader,file={regs},addr={SOC_AT:#x},force-raw=on"]  # fmt: skip
            # Com -icount os núcleos da VM se revezam. A parte do Binder procura corridas e roda sem ele.
            cmd += [] if part == "binder" else ["-icount", "shift=0,sleep=off"]
            return run_vm.start(cmd, args.timeout)

        parts = [p for p in PARTS if not args.part or p in args.part]
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            outcome = list(pool.map(boot, parts))
    if args.log:
        args.log.write_text("".join(f"===== {part} =====\n{log}\n" for part, (log, _) in zip(parts, outcome)))
    tests, values, timed_out = [], {}, any(late for _, late in outcome)
    for part, (log, _) in zip(parts, outcome):
        found, measured = parse(log.replace("\r", ""))
        found += bandwidth(log.replace("\r", ""), tables)
        names = {t["name"] for t in tests}
        tests += [dict(t, name=f"{t['name']}-{part}" if t["name"] in names and t["state"] != "PASS" else t["name"])
                  for t in found if t["name"] not in names or t["state"] != "PASS"]  # fmt: skip
        values.update(measured)
    for t in tests:
        print(f"{t['state']:5} {t['name']}: {t['detail']}")
    for name, v in values.items():
        print(f"MEDE  {name}: {v['value']:g} {v['unit']}")
    failed = [t for t in tests if t["state"] == "FAIL"]
    print(f"\n{len(tests)} verificações, {len(failed)} falhas" + (" (tempo esgotado)" if timed_out else ""))
    if args.json:
        args.json.write_text(json.dumps({"tests": tests, "values": values}, indent=2, ensure_ascii=False) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.SubprocessError as e:
        sys.exit(f"falhou: {e}")
