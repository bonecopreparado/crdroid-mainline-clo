# SPDX-License-Identifier: Apache-2.0
"""tests/vm/run_cpu.py sem QEMU: tabelas, registradores de mentira, voto de banda e leitura do log."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests"), str(ROOT / "tests/vm")]
import fdt  # noqa: E402
import fixtures  # noqa: E402
import run_cpu  # noqa: E402

XO = 19_200_000
# (Hz, DDR em kB/s, L3 em kB/s). A L3 pedida é frequência vezes 32 bytes.
POINTS = {0: [(691_200_000, 1804000, 614400 * 32), (1_804_800_000, 4068000, 1612800 * 32)], 1: [(710_400_000, 1804000, 614400 * 32), (2_419_200_000, 8532000, 1612800 * 32)],
          2: [(844_800_000, 1804000, 614400 * 32), (2_841_600_000, 8532000, 1612800 * 32), (3_091_200_000, 8532000, 1612800 * 32)]}  # fmt: skip


def phone():
    cells = fixtures.cells
    tree = {"cpus": {}, **{f"tabela{d}": {"phandle": cells(d + 1), **{f"opp-{hz}": {"opp-hz": cells(0, hz), "opp-peak-kBps": cells(ddr, l3)} for hz, ddr, l3 in points}}
                           for d, points in POINTS.items()}}  # fmt: skip
    # Fora de ordem, para provar que quem manda é o reg.
    for cpu in (7, 0, 1, 2, 3, 4, 5, 6):
        domain = next(d for d, members in run_cpu.DOMAINS.items() if cpu in members)
        tree["cpus"][f"cpu@{cpu * 0x100:x}"] = {"reg": cells(0, cpu * 0x100), "operating-points-v2": cells(domain + 1), "qcom,freq-domain": cells(9, domain),
                                                "capacity-dmips-mhz": cells((448, 1024, 1024)[domain]), "dynamic-power-coefficient": cells(100 + domain)}  # fmt: skip
    return fdt.parse(fixtures.fdt(tree))


class Cpu(unittest.TestCase):
    def setUp(self):
        self.cpus, self.tables = run_cpu.phone_cpus(phone())

    def test_le_o_aparelho(self):
        self.assertEqual([c["domain"] for c in self.cpus], [0] * 4 + [1] * 3 + [2])
        self.assertEqual([c["capacity"] for c in self.cpus], [448] * 4 + [1024] * 4)
        self.assertEqual(self.tables[0][0], (691_200_000, [1804000, 614400 * 32]))

    def test_teto_do_865_e_pontos_escondidos(self):
        l3, domains = run_cpu.luts(self.tables)
        self.assertEqual(domains[2][-1], 2_841_600_000)  # 3091,2 MHz é do 865+
        self.assertEqual(domains[0][:3], [300_000_000, 403_200_000, 518_400_000])
        self.assertEqual(l3, [614_400_000, 1_612_800_000])

    def test_registradores(self):
        """A mesma conta que o qcom-cpufreq-hw faz na volta tem que dar as frequências da tabela."""
        raw, (l3, domains) = run_cpu.registers(self.tables), run_cpu.luts(self.tables)
        for page, freqs in enumerate((l3, *(domains[d] for d in (0, 1, 2)))):
            got = []
            for i in range(len(freqs) + 1):
                value = struct.unpack_from("<I", raw, page * run_cpu.PAGE + run_cpu.LUT_FREQ + i * 4)[0]
                got.append((value & 0xFF) * XO if value >> 30 else run_cpu.GPLL0 // 2)
            self.assertEqual(got[:-1], freqs)
            self.assertEqual(got[-1], got[-2])  # entrada repetida: fim da LUT
            self.assertEqual(struct.unpack_from("<I", raw, page * run_cpu.PAGE)[0], 1)

    def test_voto_de_banda(self):
        _, domains = run_cpu.luts(self.tables)
        top, low = len(domains[1]) - 1, len(domains[0]) - 2
        self.assertEqual(domains[0][low], 691_200_000)
        line = "BANDA voto {} {} 0 {} {}\n"
        good = run_cpu.bandwidth(line.format(low, top, 8532000, 1), self.tables)
        self.assertEqual(good[0]["state"], "PASS", good)
        for ddr, l3 in ((4068000, 1), (8532000, 0)):
            self.assertEqual(run_cpu.bandwidth(line.format(low, top, ddr, l3), self.tables)[0]["state"], "FAIL")
        self.assertEqual(run_cpu.bandwidth("nada", self.tables), [])

    def test_arvore_da_vm(self):
        seen = {}

        def fake(cmd, **_):
            if "dts" == cmd[cmd.index("-O") + 1]:
                return "/dts-v1/;\n/ { };\n"
            seen["texto"] = Path(cmd[-1]).read_text()

        with tempfile.TemporaryDirectory() as d, mock.patch.object(run_cpu, "run", fake):
            run_cpu.device_tree(Path(d), self.cpus, self.tables, "qemu.dtb")
        text = seen["texto"]
        self.assertEqual(text.count("capacity-dmips-mhz"), 8)
        self.assertIn("cpu@7 { capacity-dmips-mhz = <1024>; dynamic-power-coefficient = <102>; qcom,freq-domain = <&freq 2>;", text)
        self.assertIn("opp-hz = /bits/ 64 <2841600000>; opp-peak-kBps = <8532000 51609600>;", text)
        self.assertEqual(text.count("{"), text.count("}"))

    def test_leitura_do_log(self):
        tests, values = run_cpu.parse("TEST eas PASS ligado\nMEDE subida 125.5 ms\nMEDE balanceamento lb_count=12\nTEST fim PASS\n")
        self.assertEqual({t["name"]: t["state"] for t in tests}, {"eas": "PASS", "fim": "PASS", "sem-oops": "PASS"})
        self.assertEqual(values, {"subida": {"value": 125.5, "unit": "ms"}, "balanceamento-lb_count": {"value": 12.0, "unit": "vezes"}})
        states = {t["name"]: t["state"] for t in run_cpu.parse("TEST eas PASS\n[ 1.0] WARNING: possible circular locking dependency\n")[0]}
        self.assertEqual((states["fim"], states["sem-oops"]), ("FAIL", "FAIL"))


if __name__ == "__main__":
    unittest.main()
