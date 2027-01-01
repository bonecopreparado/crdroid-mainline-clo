# SPDX-License-Identifier: Apache-2.0
"""tools/gpu_opp.py e tools/soc_map.py com uma árvore, um DTB e um aparelho de mentira."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import fixtures  # noqa: E402
import gpu_opp  # noqa: E402
import soc_map  # noqa: E402

LEVELS = {"RETENTION": 16, "LOW_SVS": 64, "SVS": 128, "SVS_L1": 192, "SVS_L2": 224, "NOM": 256, "NOM_L1": 320, "TURBO": 384, "TURBO_L1": 416}
POINTS = [("opp-670000000", 670, "NOM_L1", 10944000, 0xA), ("opp-587000000", 587, "NOM", 10944000, 0xB), ("opp-525000000", 525, "SVS_L2", 6220000, 0xF),
          ("opp-305000000", 305, "LOW_SVS", 1804000, 0xF)]  # fmt: skip


def node(name, mhz, level, kbps, mask, extra=""):
    return (f"\t\t\t\t{name} {{\n\t\t\t\t\topp-hz = /bits/ 64 <{mhz}000000>;\n\t\t\t\t\topp-level = <RPMH_REGULATOR_LEVEL_{level}>;\n"
            f"\t\t\t\t\topp-peak-kBps = <{kbps}>;\n\t\t\t\t\topp-supported-hw = <{mask:#x}>;\n{extra}\t\t\t\t}};\n")  # fmt: skip


def dtb(points):
    """[(nome, MHz, nível, kB/s, máscara, turbo)] → DTB."""
    cells = fixtures.cells
    table = {name: {"opp-hz": cells(0, mhz * 10**6), "opp-level": cells(LEVELS[level]), "opp-peak-kBps": cells(kbps), "opp-supported-hw": cells(mask),
                    **({"turbo-mode": b""} if turbo else {})} for name, mhz, level, kbps, mask, turbo in points}  # fmt: skip
    return fixtures.fdt({"soc@0": {"gpu@3d00000": {"opp-table": table}}})


class Tree(unittest.TestCase):
    """Uma árvore de kernel, um DTB e uma unidade de mentira. Não tem teste próprio."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.kernel = self.top / "kernel"
        self.write(gpu_opp.LEVELS, "".join(f"#define RPMH_REGULATOR_LEVEL_{k}\t{v}\n" for k, v in LEVELS.items()))
        self.write(gpu_opp.DTSI, "gpu_opp_table: opp-table {\n" + "".join(node(*p) for p in POINTS) + "};\n")
        self.write(gpu_opp.DTS, "/* &gpu_opp_table { opp-1 { }; }; em comentário não vale */\n")
        self.catalog("{ 0, 0 }, { 1, 1 }, { 2, 3 }, { 3, 2 },")
        self.dtb = self.top / "r8q.dtb"
        self.dtb.write_bytes(dtb([(*p, False) for p in POINTS]))

    def write(self, path, text):
        file = self.kernel / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def catalog(self, pairs):
        self.write(gpu_opp.CATALOG, f".speedbins = ADRENO_SPEEDBINS(\n{{ 9, 9 }},\n),\nCHIP(0x06050002)\n.speedbins = ADRENO_SPEEDBINS(\n{pairs}\n\t\t),\n")

    def unit(self, mhz, levels=(0, 16, 64, 128, 224, 256, 320, 384, 416), turbo=(), **gpu):
        points = [{"hz": m * 10**6, "level": 0, "available": True, "turbo": m in turbo} for m in mhz]
        data = {"gpu": {"hz": [m * 10**6 for m in mhz], "limit_hz": max(mhz) * 10**6, "points": points, **gpu}, **({"levels": {"gfx": list(levels)}} if levels else {})}
        file = self.top / "unidade.json"
        file.write_text(json.dumps(data))
        return file

    def tool(self, *args):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/gpu_opp.py"), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return r.returncode, r.stdout

    def inventory(self, *args):
        return self.tool("inventory", "--source", self.kernel, "--dtb", self.dtb, *args)

    def check(self, *args):
        return self.tool("check", "--source", self.kernel, *args)


class Kernel(Tree):
    def test_tres_niveis_batem(self):
        code, out = self.inventory("--unit", self.unit((305, 525, 587)))
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"\| 587000000 \| NOM \| 10944000 \| - \| 0xb \| sim \| sim \| sim \| - \|")
        self.assertRegex(out, r"\| 670000000 .* \| sim \| sim \| não \| outra classe de chip \|")
        self.assertIn("máscara 0x1, fusível 0: 587 MHz ← este aparelho", out)
        self.assertIn("máscara 0x4, fusível 3: 525 MHz", out)

    def test_classe_do_aparelho(self):
        out = self.inventory("--unit", self.unit((305, 525, 587, 670)))[1]
        self.assertEqual(out.count("← este aparelho, ou a outra de mesma lista"), 2)
        code, out = self.inventory("--unit", self.unit((305, 400)))
        self.assertEqual(code, 2)
        self.assertIn("não batem com nenhuma classe", out)

    def test_fusivel_que_o_driver_nao_conhece(self):
        self.assertIn("fusível 4: o driver não conhece e usa a máscara 0x1, com 587 MHz", self.inventory()[1])
        self.catalog("{ 0, 0 }, { 1, 1 }, { 2, 3 }, { 3, 2 }, { 4, 1 },")
        out = self.inventory()[1]
        self.assertNotIn("não conhece", out)
        self.assertIn("máscara 0x2, fusível 1 ou 4: 670 MHz", out)

    def test_dtb_de_outra_arvore(self):
        self.dtb.write_bytes(dtb([(*p[:3], 999, p[4], False) for p in POINTS[1:]]))
        code, out = self.inventory()
        self.assertEqual(code, 1)
        self.assertIn("está no DTS e não entrou no DTB", out)
        self.assertIn("o DTB tem outros valores", out)

    def test_dts_do_aparelho_muda_a_tabela(self):
        self.write(gpu_opp.DTS, "&gpu_opp_table {\n\t/delete-node/ opp-305000000;\n\topp-525000000 {\n\t\tqcom,opp-acd-level = <0x802b5ffd>;\n\t};\n"
                   + node("opp-670000000-1", 670, "NOM_L1", 10944000, 0x1, "\t\tturbo-mode;\n") + "};\n")  # fmt: skip
        points = gpu_opp.from_source(self.kernel)
        self.assertNotIn("opp-305000000", points)
        self.assertEqual(points["opp-525000000"]["acd"], 0x802B5FFD)
        self.assertTrue(points["opp-670000000-1"]["turbo"])
        self.assertEqual(gpu_opp.classes(points)[0][-1], 587 * 10**6)
        self.dtb.write_bytes(dtb([(*p, False) for p in POINTS[:3]] + [("opp-670000000-1", 670, "NOM_L1", 10944000, 0x1, True)]))
        out = self.inventory("--unit", self.unit((525, 587, 670), turbo=(670,)))[1]
        self.assertRegex(out, r"\| 0x1 \| sim \| sim \| sim \| bloqueado até escrever 1 em turbo")

    def test_ponto_sem_tensao_documentada_nunca_passa(self):
        """Nem quando o aparelho tem o nível de tensão mais alto e vaga na tabela."""
        for mhz, level in ((680, "NOM_L1"), (840, "TURBO_L1"), (862, "TURBO_L1"), (896, "TURBO_L1"), (900, "TURBO_L1"), (900, "TURBO"), (1487, "TURBO_L1")):
            with self.subTest(mhz):
                code, out = self.check("--unit", self.unit((305, 525, 587)), "--mhz", mhz, "--level", level)
                self.assertEqual(code, 1, out)
                self.assertIn(f"ninguém documentou a tensão de {mhz} MHz", out)
                self.assertIn(f"{mhz} MHz em {level}: bloqueado", out)
        code, out = self.check("--unit", self.unit((305, 525, 587)), "--known")
        self.assertEqual((code, out.count("| bloqueado |")), (1, 7))

    def test_um_ponto_nao_se_documenta_sozinho(self):
        """Pôr o ponto na tabela, marcado como turbo ou não, não prova a tensão dele."""
        for extra in ("\t\tturbo-mode;\n", ""):
            self.write(gpu_opp.DTS, "&gpu_opp_table {\n" + node("opp-905000000", 905, "TURBO_L1", 10944000, 0xF, extra) + "};\n")
            code, out = self.check("--mhz", 905, "--level", "TURBO_L1")
            self.assertEqual(code, 1, out)
            self.assertIn("ninguém documentou a tensão de 905 MHz", out)

    def test_ponto_documentado_em_outra_classe(self):
        code, out = self.check("--unit", self.unit((305, 525, 587)), "--mhz", 670, "--level", "NOM_L1")
        self.assertEqual(code, 0, out)
        self.assertIn("Neste chip é overclock", out)
        self.assertIn("candidato a teste físico", out)
        self.assertIn("a deste chip é uma delas", self.check("--unit", self.unit((305, 525, 587, 670)), "--mhz", 670, "--level", "NOM_L1")[1])
        code, out = self.check("--mhz", 670, "--level", "NOM_L1")
        self.assertEqual(code, 3)
        self.assertIn("falta medir", out)

    def test_tensao_menor_que_a_documentada(self):
        code, out = self.check("--unit", self.unit((305, 525, 587)), "--mhz", 670, "--level", "NOM")
        self.assertEqual(code, 1)
        self.assertIn("670 MHz está documentado em NOM_L1, não em NOM", out)

    def test_nivel_que_o_aparelho_nao_tem(self):
        code, out = self.check("--unit", self.unit((305, 525, 587), levels=(0, 16, 64, 128, 224, 256)), "--mhz", 670, "--level", "NOM_L1")
        self.assertEqual(code, 1)
        self.assertIn('"Level 320 not found in the RPMh list"', out)

    def test_vagas_do_trustzone(self):
        many = [(f"opp-{300 + n}000000", 300 + n, "SVS", 1804000, 0x1) for n in range(10)]
        self.write(gpu_opp.DTSI, "gpu_opp_table: opp-table {\n" + "".join(node(*p) for p in [*many, ("opp-670000000", 670, "NOM_L1", 10944000, 0xA)]) + "};\n")
        code, out = self.check("--unit", self.unit(tuple(300 + n for n in range(10))), "--mhz", 670, "--level", "NOM_L1")
        self.assertEqual(code, 1)
        self.assertIn("11 pontos. adreno_tz_start() aceita 10", out)
        self.assertIn("simple_ondemand", out)

    def test_entrada_ruim(self):
        self.assertEqual(self.check("--mhz", 670, "--level", "ALTO")[0], 2)
        self.assertEqual(self.check("--mhz", 670)[0], 2)
        self.write(gpu_opp.DTSI, "nada")
        self.assertEqual(self.inventory()[0], 2)


RAW = {
    "cpu7": "== related_cpus\n7\n== scaling_available_frequencies\n844800 2841600 \n== scaling_boost_frequencies\n\n== cpuinfo_max_freq\n2841600\n"
            "== scaling_max_freq\n2265600\n== scaling_governor\nschedutil\n== scaling_cur_freq\n2841600\n== cpuinfo_cur_freq\n2265600\n",
    "gpu": "== available_frequencies\n305000000 587000000\n== governor\nmsm-adreno-tz\n== max_freq\n587000000\n== cur_freq\n305000000\n",
    "gpu-pontos": "opp:305000000 305000000 64 Y N\nopp:670000000 670000000 320 Y Y\n",
    "tensoes": "0x30010: mx.lvl [00 00 10 00 40 00]\n0x30030: gfx.lvl [00 00 10 00 40 00 40 01 a0 01 00 00 00 00]\n",
    "dram": "200000000\n2736000000\n", "banda": " node  tag avg peak\nebi    1000   6220000\n  3d00000.gpu   0  0  6220000\nepss_l3_slave  0 42393600\n",
    "grupos": "top-app 1024\nbackground 1024\n",
    "interrupcoes": "           CPU0       CPU1       CPU2       CPU3       CPU4       CPU5       CPU6       CPU7\n"
                    " 11:     500000     400000     300000     300000     100000     100000     100000     100000 GICv3  27 Level     arch_timer\n"
                    " 45:       9000          0          0          0          0          0          0       1000 GICv3 297 Level     ufshcd\n"
                    " 52:       3000          0          0          0          0          0          0          0 GICv3 332 Level     gpu-irq\n"
                    "IPI0:    100000     100000     100000     100000     100000     100000     100000     100000 Rescheduling interrupts\n",
    "termico": "gpu-top-thermal 45000\n", "dissipadores": "devfreq-3d00000.gpu 0 6\n", "gpu-turbo": None,
}  # fmt: skip


class Map(unittest.TestCase):
    def test_le_o_que_o_aparelho_respondeu(self):
        got = soc_map.parse(RAW)
        self.assertEqual(got["levels"]["gfx"], [0, 16, 64, 320, 416])
        self.assertEqual((got["cpu"]["7"]["requested_khz"], got["cpu"]["7"]["hardware_khz"], got["cpu"]["7"]["limit_khz"]), (2841600, 2265600, 2265600))
        self.assertEqual(got["gpu"]["points"][1], {"hz": 670000000, "level": 320, "available": True, "turbo": True})
        self.assertEqual(got["votes_kbps"], {"ebi": 6220000, "epss_l3_slave": 42393600})
        self.assertEqual((got["dram_hz"], got["zones"], got["cooling"]), ([200000000, 2736000000], {"gpu-top-thermal": 45.0}, {"devfreq-3d00000.gpu": [0, 6]}))
        self.assertIn("gpu-turbo", got["denied"])
        text = soc_map.table(got)
        self.assertIn("2 pontos, 200 a 2736 MHz", text)
        self.assertIn("670 só no laboratório", text)
        self.assertEqual(got["interrupts"], {"total": [12000, 0, 0, 0, 0, 0, 0, 1000], "ufs": [9000, 0, 0, 0, 0, 0, 0, 1000], "gpu": [3000] + [0] * 7})
        self.assertIn("núcleo 0: total 92%, ufs 90%, gpu 100%", text)
        self.assertIn("O fundo pesa tanto quanto o app da tela", text)
        self.assertNotIn("O fundo pesa", soc_map.table({**got, "cpu_shares": {"top-app": 1024, "background": 51}}))

    def test_nada_vira_zero_quando_falta(self):
        got = soc_map.parse(dict.fromkeys(soc_map.READS))
        self.assertNotIn("levels", got)
        self.assertNotIn("dram_hz", got)
        self.assertNotIn("interrupts", got)
        self.assertEqual(soc_map.interrupts("formato que mudou\n 1: a b c\n"), {})
        self.assertIn("negado", soc_map.table(got))

    def test_so_le(self):
        """Nenhum comando escreve, e o debugfs só é lido em caminhos fixos."""
        for name, command in soc_map.READS.items():
            self.assertNotRegex(command, r"(?<![0-9&])>|\b(setprop|rm|dd|tee|mount|find)\b|-r\b", name)
            for path in re.findall(r"/sys/kernel/debug/\S+", command):
                self.assertNotIn("*", path, name)
                self.assertNotIn("mhi", path, name)


if __name__ == "__main__":
    unittest.main()
