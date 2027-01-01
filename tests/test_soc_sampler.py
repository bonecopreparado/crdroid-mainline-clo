# SPDX-License-Identifier: Apache-2.0
"""tools/soc_sampler.c, compilado para esta máquina, contra um sysfs e um dumpsys de mentira."""
import json
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import fake_phone  # noqa: E402

RAMP = "/sys/devices/system/cpu/cpufreq/policy{}/schedutil/rampup_us"


class Sampler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.dir.name) / "sampler"
        fake_phone.compile_sampler(cls.binary)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, *args, status=0, period=16666667, layers=(fake_phone.LAYER,), **kw):
        env = fake_phone.build(self.root, layers=layers, **kw)
        begin = time.clock_gettime_ns(time.CLOCK_MONOTONIC) - 10**9
        (self.root / "estado.json").write_text(json.dumps({"status": status, "period": period, "layers": layers, "start": begin}))
        return subprocess.Popen([self.binary, "--root", self.root, *map(str, args)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def finish(self, process):
        out = process.communicate(timeout=60)[0]
        lines = {}
        for line in out.splitlines():
            lines.setdefault(line[:1], []).append(line.split(" ", 1)[1] if " " in line else "")
        return process.returncode, lines, out

    def test_relogio_real_da_gpu(self):
        """O cur_freq de mentira diz 305 MHz. O contador diz outra coisa, e é ele que vale."""
        def first(gpu):
            self.tmp.cleanup()
            self.tmp = tempfile.TemporaryDirectory()
            self.root = Path(self.tmp.name)
            code, lines, out = self.finish(self.start("--seconds", 1, "--interval", 200, gpu=gpu))
            self.assertEqual(code, 0, out)
            names = lines["C"][0].split()
            return [dict(zip(names, line.split()[1:])) for line in lines["S"]]

        rows = first(((587, 11),))
        self.assertEqual((rows[0]["gpu_real"], rows[0]["gpu_cur"], rows[0]["gpu_on"]), ("587000000", "305000000", "-"))
        self.assertEqual({(r["gpu_real"], r["gpu_on"]) for r in rows[1:]}, {("-", "0")})  # o fluxo parou: GPU desligada
        # Duas frequências com um desligamento no meio: a média pesa pelo tempo e o buraco não entra na conta.
        self.assertEqual(first(((670, 11), (305, 11)))[0]["gpu_real"], "487500000")
        self.assertEqual(first(((587, 1),))[0]["gpu_real"], "-")  # uma amostra só não dá intervalo

    def text(self, path):
        return (self.root / path.lstrip("/")).read_text().strip()

    def test_colunas_e_valores(self):
        code, lines, out = self.finish(self.start("--seconds", 1, "--interval", 200))
        self.assertEqual(code, 0, out)
        names = lines["C"][0].split()
        row = dict(zip(names, lines["S"][0].split()[1:]))
        self.assertEqual(len(names), len(lines["S"][0].split()) - 1)
        want = {"cpu7_req": "844800", "cpu7_hw": "844700", "cpu4_max": "2419200", "gpu_cur": "305000000", "gpu_load": "42", "psi_cpu_us": "1000",
                "psi_mem_us": "7", "psi_io_us": "11", "majfault": "12", "refault_file": "4", "swap_out": "9", "ddr_peak_kbps": "6220000",
                "l3_peak_kbps": "42393600", "batt_dc": "310", "batt_ua": "-512000", "batt_pct": "81", "tz_gpu-top-thermal": "50000",
                "cool_devfreq-3d00000.gpu": "0"}  # fmt: skip
        self.assertEqual({k: row.get(k) for k in want}, want)
        self.assertGreaterEqual(len(lines["S"]), 4)
        self.assertEqual(lines["T"][0].split()[1], "0")
        self.assertIn("Z", lines)

    def test_leitura_negada_vira_traco(self):
        process = self.start("--seconds", 1, "--interval", 200)
        code, lines, _ = self.finish(process)
        self.assertEqual(code, 0)
        (self.root / "sys/kernel/debug/interconnect/interconnect_summary").unlink()
        env = {"PATH": f"{self.root}/bin:/usr/bin:/bin", "FAKE_STATE": str(self.root / "estado.json"), "FAKE_LOG": "/dev/null"}
        out = subprocess.run([self.binary, "--root", self.root, "--seconds", "1"], env=env, stdout=subprocess.PIPE, text=True).stdout
        names = re.search(r"^C (.*)", out, re.M).group(1).split()
        first = re.search(r"^S (.*)", out, re.M).group(1).split()[1:]
        self.assertEqual(dict(zip(names, first))["ddr_peak_kbps"], "-")

    def test_quadros_sem_repetir_e_sem_perder(self):
        code, lines, out = self.finish(self.start("--seconds", 3, "--package", "com.exemplo.jogo", "--frames-ms", 300))
        self.assertEqual(code, 0, out)
        self.assertEqual(lines["L"], [fake_phone.LAYER])
        shown = [int(x.split()[1]) for x in lines["F"]]
        self.assertEqual(shown, sorted(set(shown)))
        self.assertNotIn("G", lines)
        self.assertGreater(len(shown), 150)

    def test_perda_de_quadros_e_declarada(self):
        code, lines, _ = self.finish(self.start("--seconds", 3, "--package", "com.exemplo.jogo", "--frames-ms", 1000, period=2000000))
        self.assertEqual(code, 0)
        self.assertIn("G", lines)

    def test_opcao_vai_e_volta(self):
        process = self.start("--seconds", 1, "--set", "cpu-rampup=16000", "--set", "gpu-bw-boost=1")
        time.sleep(0.5)
        self.assertEqual([self.text(RAMP.format(n)) for n in (0, 4, 7)], ["16000"] * 3)
        code, lines, out = self.finish(process)
        self.assertEqual(code, 0, out)
        self.assertEqual([self.text(RAMP.format(n)) for n in (0, 4, 7)], ["0"] * 3)
        self.assertEqual(self.text("/sys/module/msm/parameters/bw_boost"), "N")
        self.assertIn("cpu-rampup 0 16000", lines["O"])

    def test_volta_a_escolha_marcada(self):
        mode = self.root / "sys/kernel/debug/sched/preempt"
        mode.parent.mkdir(parents=True, exist_ok=True)
        mode.write_text("(full) lazy \n")
        code, lines, out = self.finish(self.start("--seconds", 1, "--set", "preempt=lazy"))
        self.assertEqual(code, 0, out)
        self.assertIn("preempt full lazy", lines["O"])
        self.assertEqual(self.text("/sys/kernel/debug/sched/preempt"), "full")

    def test_volta_tambem_quando_interrompido(self):
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(sig):
                process = self.start("--seconds", 30, "--package", "com.exemplo.jogo", "--set", "cpu-pelt=4")
                time.sleep(0.6)
                self.assertEqual(self.text("/proc/sys/kernel/sched_pelt_multiplier"), "4")
                process.send_signal(sig)
                code, lines, _ = self.finish(process)
                self.assertEqual(code, 3)
                self.assertIn("coleta interrompida", lines["A"][0])
                self.assertEqual(self.text("/proc/sys/kernel/sched_pelt_multiplier"), "1")
                self.tearDown()
                self.setUp()

    def test_recusa_opcao_desconhecida(self):
        for bad in ("tensao=900", "cpu-rampup=16000;reboot", "cpu-rampup", "sched-bore=1"):  # a última não existe neste kernel
            with self.subTest(bad):
                code, lines, _ = self.finish(self.start("--seconds", 1, "--set", "cpu-pelt=2", "--set", bad))
                self.assertEqual(code, 4)
                self.assertIn("recusada", lines["A"][0])
                self.assertEqual(self.text("/proc/sys/kernel/sched_pelt_multiplier"), "1")
                self.tearDown()
                self.setUp()

    def test_para_por_seguranca(self):
        cases = (({"battery": 460}, "bateria em 46.0"), ({"zones": {"gpu-top-thermal": 106000}}, "gpu-top-thermal em 106.0"),
                 ({"zones": {"aoss0-thermal": 40000}}, "sem leitura de temperatura"), ({"status": 4}, "estado térmico crítico"))  # fmt: skip
        for kw, text in cases:
            with self.subTest(text):
                code, lines, out = self.finish(self.start("--seconds", 20, "--interval", 100, "--package", "com.exemplo.jogo", "--set", "cpu-pelt=2", **kw))
                self.assertEqual(code, 3, out)
                self.assertIn(text, lines["A"][0])
                self.assertEqual((self.root / "am.log").read_text().strip(), "force-stop com.exemplo.jogo")
                self.assertEqual(self.text("/proc/sys/kernel/sched_pelt_multiplier"), "1")
                self.tearDown()
                self.setUp()

    def test_limite_nao_pode_ser_afrouxado(self):
        for args in (("--battery-max", 600), ("--soc-max", 115000)):
            code, _, out = self.finish(self.start("--seconds", 1, *args))
            self.assertEqual(code, 2, out)
            self.tearDown()
            self.setUp()


if __name__ == "__main__":
    unittest.main()
