# SPDX-License-Identifier: Apache-2.0
"""tools/bench_sustained.py com sessões inventadas e com um telefone de mentira de ponta a ponta."""
import csv
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import bench  # noqa: E402
import bench_sustained as bs  # noqa: E402
import fake_phone  # noqa: E402
import fake_session  # noqa: E402
import measure  # noqa: E402

TOOL = ROOT / "tools/bench_sustained.py"
ADB = r'''#!%s
import os, re, subprocess, sys
root, args = os.environ["FAKE_ROOT"], sys.argv[1:]
if args == ["devices"]:
    print("List of devices attached\nR5CN90ABCDE\tdevice"); sys.exit()
assert args[:2] == ["-s", "R5CN90ABCDE"]
args = args[2:]
if args[0] == "push":
    os.makedirs(root + os.path.dirname(args[2]), exist_ok=True)
    os.system("cp %%s %%s%%s" %% (args[1], root, args[2])); sys.exit()
command = args[1]
answers = {
    "getprop ro.product.device": "r8q", "getprop ro.boot.em.model": "SM-G780G", "getprop ro.build.version.incremental": "r8q.0123456789ab",
    "dumpsys battery": "  USB powered: false\n  level: %%s\n  temperature: 301" %% os.environ.get("FAKE_LEVEL", "80"),
    "dumpsys display": "renderFrameRate 60.0", "wm size": "Physical size: 1080x2400", "settings get system screen_brightness": "128",
    "dumpsys package com.exemplo.jogo": "    versionName=2.5 beta", "dmesg": open(root + "/dmesg").read(),
}
if command in answers:
    print(answers[command])
elif command.startswith("getprop ") or command.startswith("am start -W -n com.exemplo.jogo/.Main"):
    pass
elif command.startswith(("dumpsys thermalservice", "tail -n 1 /data", "cat /data", "rm -f /data")):
    sys.exit(subprocess.run(command.replace("/data/", root + "/data/"), shell=True).returncode)
elif "setsid " in command:
    # O coletor de verdade, neste computador, com o sysfs de mentira.
    command = command.replace("/data/", root + "/data/").replace("r8q-soc-sampler --", "r8q-soc-sampler --root %%s --" %% root)
    sys.exit(subprocess.run(command, shell=True).returncode)
else:
    sys.exit("comando inesperado: " + command)
''' % sys.executable


def data(frames=(), seconds=1800, columns=(), rows=None, **kw):
    rows = rows or [(0, []), (seconds, [])]
    return {"columns": list(columns), "samples": rows, "frames": list(frames), "lost": [], "status": [], "options": [], "abort": "", "cost": None, "ended": True,
            "seconds": seconds, **kw}  # fmt: skip


class Sums(unittest.TestCase):
    def test_metricas_de_quadro(self):
        """100 quadros de 10 ms e um de 110 ms, feitos para dar conta redonda."""
        frames, t = [0.0], 0.0
        for n in range(1000):
            t += 0.110 if n == 500 else 0.010
            frames.append(t)
        got = bs.metrics(data(frames, seconds=11))
        self.assertAlmostEqual(got["fps-avg"][0], 1001 / 11, places=6)
        self.assertAlmostEqual(got["frame-p50"][0], 10, places=6)
        self.assertAlmostEqual(got["low1"][0], 1000 / ((110 + 9 * 10) / 10), places=6)
        self.assertAlmostEqual(got["jank"][0], 0.1, places=6)
        self.assertNotIn("fps-last10", got)

    def test_dez_minutos_finais(self):
        frames = [i / 60 for i in range(60 * 1200)] + [1200 + i / 30 for i in range(30 * 600)]
        got = bs.metrics(data(frames))
        self.assertAlmostEqual(got["fps-first"][0], 60, delta=0.1)
        self.assertAlmostEqual(got["fps-last10"][0], 30, delta=0.1)
        self.assertAlmostEqual(got["low1-last10"][0], 30, delta=0.1)
        self.assertAlmostEqual(got["fps-avg"][0], 50, delta=0.1)
        self.assertAlmostEqual(got["fps-worst-window"][0], 30, delta=0.2)

    def test_tempo_ate_limitar(self):
        self.assertEqual(bs.metrics(data())["time-to-throttle"], (1800, "censored"))
        rows = [(0, [0]), (700, [0]), (701, [1]), (1800, [0])]
        self.assertEqual(bs.metrics(data(columns=["cool_devfreq-3d00000.gpu"], rows=rows))["time-to-throttle"], (701, "ok"))
        self.assertEqual(bs.metrics(data(status=[(0, 0), (300, 1)]))["time-to-throttle"], (300, "ok"))

    def test_energia(self):
        rows = [(t, [-500000, 4000000]) for t in range(0, 3601, 10)]
        found = data(columns=["batt_ua", "batt_uv"], rows=rows, seconds=3600)
        self.assertAlmostEqual(bs.energy_mwh(found), 2000)
        self.assertAlmostEqual(bs.metrics(found)["power-avg"][0], 2000)
        self.assertIsNone(bs.energy_mwh(data()))

    def test_falha_e_medida_ruim_nao_sao_a_mesma_coisa(self):
        self.assertEqual(bs.problem(data()), ("ok", ""))
        self.assertEqual(bs.problem(data(abort="bateria em 45.1 °C, limite 45.0"))[0], "fail")
        self.assertEqual(bs.problem(data(abort="coleta interrompida"))[0], "invalid")
        self.assertEqual(bs.problem(data(ended=False))[0], "fail")
        self.assertEqual(bs.problem(data(gpu_errors=2))[0], "fail")
        self.assertEqual(bs.problem(data([1.0], lost=[(0, 60)]))[0], "ok")
        self.assertEqual(bs.problem(data([1.0], lost=[(0, 100)]))[0], "invalid")

    def test_opcoes_batem_com_o_coletor(self):
        """As duas listas apontam para os mesmos arquivos."""
        source = (ROOT / "tools/soc_sampler.c").read_text(encoding="utf-8")
        table = source[source.index("} tunables[] = {") : source.index("static struct { char path")]
        for name, (place, *_) in measure.OPTIONS.items():
            if name == "window-blur":
                continue
            entry = next(line for line in table.splitlines() if f'"{name}"' in line)
            paths = entry.replace("CPU(", "/sys/devices/system/cpu/cpufreq/policy").replace(') "', "/").replace('"', "")
            for path in place.split():
                self.assertIn(path, paths)


class Report(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)

    def tool(self, *args, **kw):
        r = subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
        return r.returncode, r.stdout

    def test_relatorio_dos_pares(self):
        fake_session.pairs(self.top / "s", minutes=21)
        code, out = self.tool("report", self.top / "s", "--candidate", "extreme-sustained", "--out", self.top / "r")
        self.assertEqual(code, 0, out)
        text = (self.top / "r/relatorio.md").read_text(encoding="utf-8")
        self.assertIn("DADOS SINTÉTICOS", text)
        self.assertIn("587:", text)
        figures = sorted((self.top / "r").glob("*.svg"))
        self.assertEqual(len(figures), 3)
        for figure in figures:
            root = ET.parse(figure).getroot()
            self.assertEqual(len(root.findall("{*}path")), 12)  # seis painéis, duas linhas em cada
            self.assertIn("DADOS SINTÉTICOS", figure.read_text(encoding="utf-8"))
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/bench.py"), str(self.top / "r/medidas.csv"), "--candidate", "extreme-sustained",
                                 "--goal", "sustained-jogo"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)  # fmt: skip
        self.assertEqual(result.returncode, 3, result.stdout)
        self.assertIn("**promissor**", result.stdout)
        self.assertIn("Custo declarado", result.stdout)
        with open(self.top / "r/series.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 6 * 126)
        self.assertLess(float(rows[-1]["fps"]), 55)

    def test_sessao_que_falhou_aparece(self):
        fake_session.pairs(self.top / "s", count=1, minutes=21)
        fake_session.write(self.top / "s", "extreme-sustained", 2, 2, fake_session.raw(9, 3, abort="tz_gpu-top-thermal em 105.2 °C, limite 105.0"))
        code, out = self.tool("report", self.top / "s", "--candidate", "extreme-sustained", "--out", self.top / "r")
        self.assertEqual(code, 0, out)
        self.assertIn("fail: tz_gpu-top-thermal em 105.2", (self.top / "r/relatorio.md").read_text(encoding="utf-8"))
        rows = bench.load(self.top / "r/medidas.csv")
        self.assertEqual([r["result"] for r in rows if r["run"] == 2], ["fail"])

    def test_sem_sessoes(self):
        self.assertEqual(self.tool("report", self.top, "--candidate", "x", "--out", self.top / "r")[0], 2)

    def phone(self, **env):
        root = self.top / "fone"
        root.mkdir()
        base = fake_phone.build(root)
        (root / "estado.json").write_text(json.dumps({"status": 0, "period": 16666667, "layers": [fake_phone.LAYER],
                                                      "start": time.clock_gettime_ns(time.CLOCK_MONOTONIC) - 10**9}))  # fmt: skip
        (root / "dmesg").write_text("[1.0] msm_dpu: tudo certo\n")
        adb = root / "adb"
        adb.write_text(ADB)
        adb.chmod(0o755)
        self.env = {**base, "FAKE_ROOT": str(root), **env}
        return ["run", "--adb", adb, "--cc", shutil.which("gcc"), "--alias", "r8q-a", "--profile", "reference", "--run", 1, "--position", 1,
                "--scenario", "sustained-jogo", "--component", "com.exemplo.jogo/.Main", "--ambient", 24, "--minutes", 0.05, "--warmup", 0,
                "--poll", 0.5, "--grace", 10, "--yes"]  # fmt: skip

    def test_uma_sessao_de_ponta_a_ponta(self):
        code, out = self.tool(*self.phone(), "--set", "cpu-pelt=2", "--out", self.top / "s", env=self.env)
        self.assertEqual(code, 0, out)
        place = self.top / "s/sustained-jogo-001-reference"
        session = json.loads((place / "sessao.json").read_text(encoding="utf-8"))
        self.assertEqual({k: session[k] for k in ("build_sha", "app_version", "power_source", "refresh_hz", "gpu_errors", "options", "synthetic")},
                         {"build_sha": "0123456789ab", "app_version": "2.5", "power_source": "bateria", "refresh_hz": 60, "gpu_errors": 0,
                          "options": ["cpu-pelt=2"], "synthetic": False})  # fmt: skip
        got = bs.load(place)
        self.assertGreater(len(got["data"]["frames"]), 100)
        self.assertAlmostEqual(got["metrics"]["frame-p50"][0], 1000 / 60, delta=0.1)
        self.assertEqual((self.top / "fone/proc/sys/kernel/sched_pelt_multiplier").read_text().strip(), "1")
        self.assertFalse(list((self.top / "fone/data/local/tmp").iterdir()))
        self.assertNotIn("R5CN90ABCDE", out + (place / "bruto.txt").read_text())
        code, out = self.tool("run", *self.phone_args(place), "--out", self.top / "s", env=self.env)
        self.assertIn("já existe", out)

    def phone_args(self, _):
        adb = self.top / "fone/adb"
        return ["--adb", adb, "--cc", shutil.which("gcc"), "--alias", "r8q-a", "--profile", "reference", "--run", 1, "--position", 1, "--scenario",
                "sustained-jogo", "--component", "com.exemplo.jogo/.Main", "--ambient", 24, "--minutes", 0.05, "--warmup", 0, "--yes"]  # fmt: skip

    def test_recusas(self):
        base = self.phone(FAKE_LEVEL="40")
        code, out = self.tool(*base, "--out", self.top / "s", env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("a bateria está em 40%", out)
        for extra, text in ((("--set", "gpu-turbo=1"), "OC-R8Q.md"), (("--set", "tensao=1"), "opção desconhecida"), (("--alias", "r5cn90abcde"), "número de série"),
                            (("--scenario", "jogo"), "começa com sustained-"), (("--minutes", "300"), "até 120")):  # fmt: skip
            with self.subTest(text):
                code, out = self.tool(*base, *extra, "--out", self.top / "s", env=self.env)
                self.assertEqual(code, 2)
                self.assertIn(text, out)
        code, out = self.tool(*base, "--out", ROOT / "out/sessoes", env=self.env)
        self.assertIn("repositório Git", out)


if __name__ == "__main__":
    unittest.main()
