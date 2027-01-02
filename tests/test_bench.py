# SPDX-License-Identifier: Apache-2.0
"""Regras de aceite de tools/bench.py com medidas inventadas."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bench  # noqa: E402

BASE = [500, 505, 498, 502, 501]
SHA = {"reference": "a" * 40, "reference-aa": "a" * 40}
UNIT = {name: unit for name, (unit, _, _) in bench.METRICS.items()}


def rows(profile, values, scenario="app-start", metric="ttid", unit=None, energy=10.0, start=30, end=35, hz=120, ambient=24, result="ok",
         alias="r8q-a", first=1):  # fmt: skip
    return [
        [SHA.get(profile, "b" * 40), profile, alias, scenario, i, hz, ambient, start, end, metric, unit or UNIT[metric], v, energy, "", result]
        for i, v in enumerate(values, first)
    ]


def conditions(group, position=(1, 2), app="1.0", resolution="1080x2400", brightness="128", power="bateria", cooling="nenhuma", battery=80):
    """As mesmas linhas com as colunas da versão 2. A posição alterna a cada rodada."""
    return [[*r, position[r[4] % 2], app, resolution, brightness, power, cooling, battery] for r in group]


class Bench(unittest.TestCase):
    def run_tool(self, *groups, header=",".join(bench.FIELDS), candidate="daily", goal="app-start", extra=()):
        with tempfile.TemporaryDirectory() as d:
            source, out = Path(d) / "m.csv", Path(d) / "s.json"
            source.write_text(header + "\n" + "".join(",".join(map(str, r)) + "\n" for g in groups for r in g), encoding="utf-8")
            r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/bench.py"), str(source), "--candidate", candidate, "--goal", goal,
                                "--json", str(out), *extra], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
            self.json = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        return r.returncode, r.stdout.decode()

    def expect(self, code, text, *groups, **kw):
        got, out = self.run_tool(*groups, **kw)
        self.assertEqual(got, code, out)
        self.assertIn(text, out)
        return out

    def test_aceita_ganho_claro(self):
        self.expect(0, "**aceitar**", rows("reference", BASE), rows("daily", [v * 0.94 for v in BASE]))

    def test_direcao_e_da_metrica(self):
        """Dez por cento a mais de segundos é pior para carregar e melhor para resistir ao calor."""
        more = [v * 1.1 for v in BASE]
        self.expect(1, "ganho de -10.0%", rows("reference", BASE, metric="load-time"), rows("performance", more, metric="load-time"), candidate="performance")
        self.expect(0, "**aceitar**", rows("reference", BASE, metric="time-to-throttle"), rows("performance", more, metric="time-to-throttle"),
                    candidate="performance")  # fmt: skip
        self.expect(0, "**aceitar**", rows("reference", BASE, metric="fps-avg"), rows("daily", [v * 1.05 for v in BASE], metric="fps-avg"))

    def test_rejeita_ganho_pequeno(self):
        self.expect(1, "mínimo +3.0%", rows("reference", BASE), rows("daily", [v * 0.98 for v in BASE]))

    def test_ruido_nao_vira_ganho(self):
        noisy = [400, 600, 500, 450, 560]
        self.expect(3, "não se separa do ruído", rows("reference", noisy), rows("daily", [v * 0.96 for v in noisy]))
        self.expect(3, "não se separa do ruído", rows("reference", BASE), rows("daily", [470, 475, 468, 560, 555]))

    def test_ruido_medido_por_rodadas_iguais(self):
        """Uma referência que parece estável, mas que muda 8% quando comparada com ela mesma."""
        gain = rows("daily", [v * 0.94 for v in BASE])
        same = rows("reference-aa", [v * f for v, f in zip(BASE, (1.08, 0.93, 1.07, 0.92, 1.08))])
        self.expect(0, "Sem rodadas A/A", rows("reference", BASE), gain)
        self.expect(3, "ruído de 8.0%", rows("reference", BASE), gain, same, extra=("--aa", "reference-aa"))

    def test_poucos_pares(self):
        self.expect(3, "4 pares válidos, são precisos 5", rows("reference", BASE[:4]), rows("daily", [v * 0.9 for v in BASE[:4]]))

    def test_tres_sessoes_longas_sao_triagem(self):
        kw = {"scenario": "sustained-jogo", "metric": "fps-last10"}
        better = [v * 1.05 for v in BASE]
        self.expect(3, "**promissor**", rows("reference", BASE[:3], **kw), rows("performance", better[:3], **kw), candidate="performance", goal="sustained-jogo")
        self.assertEqual(self.json["lines"][0]["p"], 1 / 8)
        self.expect(0, "**aceitar**", rows("reference", BASE, **kw), rows("performance", better, **kw), candidate="performance", goal="sustained-jogo")

    def test_so_a_principal_precisa_ganhar(self):
        kw = {"scenario": "scroll"}
        flat = rows("reference", BASE, metric="frame-p95", **kw), rows("daily", BASE, metric="frame-p95", **kw)
        gain = rows("reference", BASE, metric="frame-p99", **kw), rows("daily", [v * 0.9 for v in BASE], metric="frame-p99", **kw)
        self.expect(0, "`scroll/frame-p99`", *flat, *gain, goal="scroll")
        self.expect(1, "mínimo +3.0%", *flat, *gain, goal="scroll", extra=("--primary", "frame-p95"))
        self.expect(2, "Escolha a métrica principal", *flat, *gain, goal="scroll", extra=("--primary", "ttid"))

    def test_energia_e_temperatura_do_perfil_diario(self):
        good = [v * 0.9 for v in BASE]
        self.expect(1, "energia por tarefa", rows("reference", BASE), rows("daily", good, energy=10.5))
        self.expect(0, "**aceitar**", rows("reference", BASE), rows("performance", good, energy=10.5), candidate="performance")
        self.expect(1, "°C no fim", rows("reference", BASE), rows("daily", good, end=37.5))
        self.expect(3, "sem energia", rows("reference", BASE, energy=""), rows("daily", good, energy=""))

    def test_perfil_extremo_declara_o_custo(self):
        good = [v * 0.9 for v in BASE]
        for name in ("extreme-burst", "extreme-sustained", "oc-lab"):
            self.expect(0, "+40.0% de energia por tarefa, +6.0 °C no fim", rows("reference", BASE), rows(name, good, energy=14, end=41), candidate=name)
        self.expect(1, "°C no fim", rows("reference", BASE), rows("extreme-burst", good, energy=14, end=41), candidate="extreme-burst",
                    extra=("--policy", "daily"))  # fmt: skip

    def test_piora_em_outra_metrica(self):
        gain = rows("reference", BASE), rows("daily", [v * 0.9 for v in BASE])
        disk = {"scenario": "disk-busy-write", "metric": "write-512k"}
        self.expect(1, "piora de -4.0%", *gain, rows("reference", BASE, **disk), rows("daily", [v * 0.96 for v in BASE], **disk))
        fast = rows("reference", BASE), rows("extreme-burst", [v * 0.9 for v in BASE])
        self.expect(0, "**aceitar**", *fast, rows("reference", BASE, **disk), rows("extreme-burst", [v * 0.9 for v in BASE], **disk), candidate="extreme-burst")
        tail = {"scenario": "scroll", "metric": "frame-p99"}
        self.expect(1, "piora de -10.0%", *fast, rows("reference", BASE, **tail), rows("extreme-burst", [v * 1.1 for v in BASE], **tail),
                    candidate="extreme-burst")  # fmt: skip

    def test_zero_quadros_perdidos(self):
        kw = {"scenario": "shade", "metric": "missed-frames"}
        zero, some = [0] * 5, [2, 2.1, 1.9, 2, 2]
        self.expect(0, "+2.0 p.p.", rows("reference", some, **kw), rows("daily", zero, **kw), goal="shade")
        self.expect(1, "ganho de -2.0 p.p.", rows("reference", [0.1] * 5, **kw), rows("daily", [2.1] * 5, **kw), goal="shade")
        self.expect(3, "já está em zero", rows("reference", zero, **kw), rows("daily", zero, **kw), goal="shade")
        gain = rows("reference", BASE), rows("daily", [v * 0.9 for v in BASE])
        self.expect(1, "piora de -2.0 p.p.", *gain, rows("reference", zero, **kw), rows("daily", some, **kw))
        self.expect(0, "**aceitar**", *gain, rows("reference", zero, **kw), rows("daily", zero, **kw))

    def test_erro_de_integridade_rejeita_sempre(self):
        kw = {"scenario": "gpu-check", "metric": "render-errors"}
        fast = rows("reference", BASE), rows("oc-lab", [v * 0.7 for v in BASE])
        self.expect(1, "1 erro(s) a mais", *fast, rows("reference", [0] * 5, **kw), rows("oc-lab", [1] * 5, **kw), candidate="oc-lab")
        self.expect(0, "**aceitar**", *fast, rows("reference", [0] * 5, **kw), rows("oc-lab", [0] * 5, **kw), candidate="oc-lab")

    def test_sessao_que_falha_conta(self):
        good = [v * 0.9 for v in BASE]
        fell = rows("daily", [0], first=6, result="fail"), rows("reference", [500], first=6)
        out = self.expect(1, "1 sessão(ões) do candidato falharam, contra 0", rows("reference", BASE), rows("daily", good), *fell)
        self.assertIn("1 descartado(s), sessão que falhou", out)
        both = rows("daily", [0], first=6, result="fail"), rows("reference", [0], first=6, result="fail")
        self.expect(3, "da referência falharam", rows("reference", BASE), rows("daily", good), *both)

    def test_sessao_que_terminou_sem_limitar(self):
        """Quem chega ao fim sem limitação térmica resistiu pelo menos a sessão inteira."""
        kw = {"scenario": "sustained-jogo", "metric": "time-to-throttle"}
        run = dict(candidate="performance", goal="sustained-jogo", extra=("--primary", "time-to-throttle"))
        base = rows("reference", [600, 610, 590, 605, 600], **kw)
        out = self.expect(0, "≥ +200.0%", base, rows("performance", [1800] * 5, result="censored", **kw), **run)
        self.assertIn("0.031", out)
        self.expect(1, "ganho de +0.0%", rows("reference", [1800] * 5, result="censored", **kw), rows("performance", [1800] * 5, result="censored", **kw), **run)
        self.expect(1, "ganho de -50.0%", rows("reference", [1800] * 5, result="censored", **kw), rows("performance", [900] * 5, **kw), **run)
        self.expect(2, "só time-to-throttle", rows("reference", BASE, result="censored"))

    def test_descarta_par_incomparavel(self):
        good = [v * 0.9 for v in BASE]
        for kw, text in (({"start": 33}, "temperatura inicial"), ({"hz": 60}, "taxa de atualização"), ({"ambient": 30}, "ambiente"),
                         ({"result": "invalid"}, "rodada inválida")):  # fmt: skip
            with self.subTest(text):
                self.expect(3, text, rows("reference", BASE), rows("daily", good, **kw))

    def test_condicoes_do_par(self):
        header = ",".join(bench.FIELDS + bench.EXTRA)
        good = rows("daily", [v * 0.9 for v in BASE])
        base = conditions(rows("reference", BASE))
        self.expect(0, "**aceitar**", base, conditions(good, position=(2, 1)), header=header)
        for kw, text in (({"app": "1.1"}, "versão do app"), ({"resolution": "720x1600"}, "resolução"), ({"brightness": "255"}, "brilho"),
                         ({"power": "usb"}, "alimentação"), ({"cooling": "ventoinha"}, "refrigeração"), ({"battery": 40}, "nível de bateria")):  # fmt: skip
            with self.subTest(text):
                self.expect(3, f"{text} diferente", base, conditions(good, position=(2, 1), **kw), header=header)
        always = conditions(rows("reference", BASE), position=(1, 1)), conditions(good, position=(2, 2))
        self.expect(3, "alterne a ordem", *always, header=header)

    def test_nao_mistura_aparelhos_nem_builds(self):
        good = [v * 0.9 for v in BASE]
        self.expect(3, "r8q-b, app-start/ttid: 1 pares", rows("reference", BASE), rows("daily", good), rows("reference", [500], alias="r8q-b"),
                    rows("daily", [450], alias="r8q-b"))  # fmt: skip
        crossed = self.expect(3, "0 pares válidos", rows("reference", BASE), rows("daily", good, alias="r8q-b"))
        self.assertIn("sem par", crossed)
        other = [["c" * 40, *r[1:]] for r in rows("daily", [450], first=6)]
        self.expect(2, "duas builds no mesmo aparelho", rows("reference", BASE), rows("daily", good), other)

    def test_recusa_entrada_ruim(self):
        ok = rows("reference", BASE)
        self.expect(2, "cabeçalho", ok, header="a,b")
        self.expect(2, "nenhuma medida")
        self.expect(2, "nenhuma medida do cenário", ok, goal="outro")
        self.expect(2, "medida repetida", ok, ok, rows("daily", BASE))
        for index, value, text in ((0, "main", "build_sha"), (2, "r5cn90abcde", "número de série"), (10, "s", "é medida em ms, não em s"),
                                   (9, "parsecs", "sem direção"), (11, "rápido", "could not convert"), (11, 0, "positivo"), (11, "nan", "finito"),
                                   (11, "inf", "finito"), (7, "nan", "finito"), (14, "talvez", "result")):  # fmt: skip
            with self.subTest(value):
                bad = [list(r) for r in ok]
                bad[0][index] = value
                self.expect(2, text, bad)

    def test_ordem_das_linhas_nao_importa(self):
        lines = rows("reference", BASE) + rows("daily", [470, 475, 468, 510, 480])
        self.run_tool(lines)
        first = self.json
        self.run_tool(list(reversed(lines)))
        self.assertEqual(first, self.json)

    def test_p(self):
        p = bench.sign_flip_p
        self.assertEqual(p([1, 1, 1, 1, 1]), 1 / 32)
        self.assertEqual(p([-1, -1, -1, -1, -1]), 1)
        self.assertEqual(p([0, 0]), 1)
        self.assertEqual(p([1e300, 1e300]), 1 / 4)

    def test_p_usa_todos_os_pares(self):
        """A versão anterior parava no 16º par: estes 24 pareciam certeza."""
        p = bench.sign_flip_p
        mixed = [1.0] * 16 + [-3.0] * 8
        self.assertGreater(p(mixed), 0.5)
        self.assertEqual(p(mixed), p(list(reversed(mixed))))
        self.assertLess(p([1.0] * 24), 1e-4)
        exact, bench.EXACT_PAIRS = [p(g) for g in ([3, 1, -2, 4, 1, 2, -1, 3], [1, -1, 2, -2, 1, 1, 0, 0])], 0
        try:
            for want, gains in zip(exact, ([3, 1, -2, 4, 1, 2, -1, 3], [1, -1, 2, -2, 1, 1, 0, 0])):
                self.assertAlmostEqual(p(gains), want, delta=0.01)
        finally:
            bench.EXACT_PAIRS = 16

    def test_p_do_sinal(self):
        self.assertEqual(bench.sign_p([1] * 5), 1 / 32)
        self.assertEqual(bench.sign_p([1, 1, 1, 0, 0]), 1 / 8)
        self.assertEqual(bench.sign_p([0, 0]), 1)


if __name__ == "__main__":
    unittest.main()
