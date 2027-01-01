# SPDX-License-Identifier: Apache-2.0
"""Regras de aceite de tools/bench.py com medidas inventadas."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bench  # noqa: E402

BASE = [500, 505, 498, 502, 501]


def rows(profile, values, scenario="app-start", metric="cold_ms", unit="ms", energy=10.0, start=30, end=35, hz=120, ambient=24, result="ok"):
    return [
        ["a" * 40, profile, "r8q-a", scenario, i, hz, ambient, start, end, metric, unit, v, energy, "", result]
        for i, v in enumerate(values, 1)
    ]


class Bench(unittest.TestCase):
    def run_tool(self, *groups, header=",".join(bench.FIELDS), candidate="daily", goal="app-start"):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", encoding="utf-8") as f:
            f.write(header + "\n" + "".join(",".join(map(str, r)) + "\n" for g in groups for r in g))
            f.flush()
            r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/bench.py"), f.name, "--candidate", candidate, "--goal", goal],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def expect(self, code, text, *groups, **kw):
        got, out = self.run_tool(*groups, **kw)
        self.assertEqual(got, code, out)
        self.assertIn(text, out)

    def test_aceita_ganho_claro(self):
        self.expect(0, "**aceitar**", rows("reference", BASE), rows("daily", [v * 0.94 for v in BASE]))

    def test_maior_e_melhor(self):
        self.expect(0, "**aceitar**", rows("reference", BASE, unit="fps"), rows("daily", [v * 1.05 for v in BASE], unit="fps"))
        self.expect(1, "ganho de -5.0%", rows("reference", BASE, unit="fps"), rows("daily", [v * 0.95 for v in BASE], unit="fps"))

    def test_rejeita_ganho_pequeno(self):
        self.expect(1, "mínimo +3%", rows("reference", BASE), rows("daily", [v * 0.98 for v in BASE]))

    def test_ruido_nao_vira_ganho(self):
        noisy = [400, 600, 500, 450, 560]
        self.expect(3, "não se separa do ruído", rows("reference", noisy), rows("daily", [v * 0.96 for v in noisy]))

    def test_pares_que_discordam(self):
        self.expect(3, "não se separa do ruído", rows("reference", BASE), rows("daily", [470, 475, 468, 560, 555]))

    def test_poucos_pares(self):
        self.expect(3, "4 pares válidos, são precisos 5", rows("reference", BASE[:4]), rows("daily", [v * 0.9 for v in BASE[:4]]))

    def test_sustentado_aceita_tres(self):
        kw = {"scenario": "sustained-gpu", "unit": "fps"}
        self.expect(0, "**aceitar**", rows("reference", BASE[:3], **kw), rows("performance", [v * 1.05 for v in BASE[:3]], **kw),
                    candidate="performance", goal="sustained-gpu")  # fmt: skip

    def test_energia_e_temperatura(self):
        good = [v * 0.9 for v in BASE]
        self.expect(1, "energia por tarefa", rows("reference", BASE), rows("daily", good, energy=10.5))
        self.expect(0, "**aceitar**", rows("reference", BASE), rows("performance", good, energy=10.5), candidate="performance")
        self.expect(1, "°C no fim", rows("reference", BASE), rows("daily", good, end=37.5))
        self.expect(3, "sem energia", rows("reference", BASE, energy=""), rows("daily", good, energy=""))

    def test_piora_em_outra_metrica(self):
        kw = {"scenario": "ufs-seq", "metric": "read", "unit": "MB/s"}
        self.expect(1, "piora de -4.0%", rows("reference", BASE), rows("daily", [v * 0.9 for v in BASE]),
                    rows("reference", BASE, **kw), rows("daily", [v * 0.96 for v in BASE], **kw))  # fmt: skip

    def test_descarta_par_incomparavel(self):
        good = [v * 0.9 for v in BASE]
        for kw, text in (({"start": 33}, "temperatura inicial"), ({"hz": 60}, "taxa de atualização"), ({"ambient": 30}, "ambiente"), ({"result": "fail"}, "resultado")):
            with self.subTest(text):
                self.expect(3, text, rows("reference", BASE), rows("daily", good, **kw))

    def test_recusa_entrada_ruim(self):
        ok = rows("reference", BASE)
        self.expect(2, "cabeçalho", ok, header="a,b")
        self.expect(2, "nenhuma medida")
        self.expect(2, "nenhuma medida do cenário", ok, goal="outro")
        self.expect(2, "medida repetida", ok, ok, rows("daily", BASE))
        for index, value, text in ((0, "main", "build_sha"), (2, "r5cn90abcde", "número de série"), (10, "parsecs", "sem direção"),
                                   (11, "rápido", "could not convert"), (11, 0, "positivo"), (14, "talvez", "result")):  # fmt: skip
            with self.subTest(text):
                bad = [list(r) for r in ok]
                bad[0][index] = value
                self.expect(2, text, bad)

    def test_p_exato(self):
        self.assertEqual(bench.sign_flip_p([1, 1, 1, 1, 1]), 1 / 32)
        self.assertEqual(bench.sign_flip_p([0, 0]), 1)


if __name__ == "__main__":
    unittest.main()
