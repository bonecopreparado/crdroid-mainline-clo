# SPDX-License-Identifier: Apache-2.0
"""tools/collect_logs.py contra um adb falso. Nenhum aparelho participa."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import collect_logs  # noqa: E402

FAKE = '''#!%s
import os, sys, time
args = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write(repr(args) + "\\n")
if args == ["devices"]:
    print("List of devices attached\\n" + os.environ.get("FAKE_DEVICES", "R5CN90ABCDE\\tdevice"))
    sys.exit()
assert args[:2] == ["-s", "R5CN90ABCDE"], args
args = args[2:]
props = {"ro.product.device": os.environ.get("FAKE_DEVICE", "r8q"), "ro.boot.em.model": "SM-G780G",
         "ro.serialno": "R5CN90ABCDE", "ro.hardware": os.environ.get("FAKE_HARDWARE", "r8q")}
command = args[1] if args[0] == "shell" else "logcat"
if command.startswith("getprop ") and command.count(" ") == 1:
    print(props.get(command.split()[1], ""))
elif command == "getprop":
    print("[ro.serialno]: [R5CN90ABCDE]\\n[ro.product.device]: [r8q]")
elif command == "dmesg":
    print("[    1.000000] wlan0 mac 00:11:22:33:44:5f\\n[    2.000000] iSerial r5cn90abcde")
    print("dmesg: klogctl: Permission denied")
elif command.startswith("logcat -b"):
    print("imei 356938035643809", flush=True)
    time.sleep(float(os.environ.get("FAKE_HANG", "0")))
elif command == "dmesg -w" or command == "logcat":
    print("linha 1.0.0.7", flush=True)
    time.sleep(0.2)
elif command == "cat /proc/uptime":
    print("123.45 456.78")
else:
    print("saida de", command[:20])
''' % sys.executable


class Collect(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-logs-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.adb, self.log = self.top / "adb", self.top / "chamadas.txt"
        self.adb.write_text(FAKE)
        self.adb.chmod(self.adb.stat().st_mode | stat.S_IXUSR)

    def run_tool(self, *args, stdin="", **env):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/collect_logs.py"), "--adb", str(self.adb), "--out", str(self.top / "logs"), *args],
                           input=stdin.encode(), env={**os.environ, "FAKE_LOG": str(self.log), **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def result(self):
        folder, = (self.top / "logs").iterdir()
        return folder, "".join(p.read_text() for p in folder.iterdir())

    def test_coleta_mascarada(self):
        code, out = self.run_tool("--yes")
        self.assertEqual(code, 0, out)
        folder, text = self.result()
        for secret in ("R5CN90ABCDE", "r5cn90abcde", "356938035643809", "00:11:22:33:44:5f"):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, str(folder) + out)
        summary = json.loads((folder / "resumo.json").read_text())
        self.assertEqual(summary["uptime_s"], "123.45")
        status = {r["arquivo"]: r["resultado"] for r in summary["arquivos"]}
        self.assertEqual(status["dmesg.txt"], "negado em parte")
        self.assertEqual(status["versao.txt"], "ok")
        times = [r["inicio_monotonico_s"] for r in summary["arquivos"]]
        self.assertEqual(times, sorted(times))

    def test_confirmacao(self):
        self.assertIn("Cancelado", self.run_tool(stdin="nao\n")[1])
        self.assertFalse((self.top / "logs").exists())
        self.assertEqual(self.run_tool(stdin="r8q\n")[0], 0)

    def test_aparelho_errado(self):
        for env, text in (({"FAKE_DEVICE": "r8s"}, "Exynos"), ({"FAKE_DEVICE": "x1q"}, "não como r8q"),
                          ({"FAKE_HARDWARE": "exynos990"}, "Exynos"), ({"FAKE_DEVICES": "R5CN90ABCDE\tunauthorized"}, "Autorize"),
                          ({"FAKE_DEVICES": "R5CN90ABCDE\tdevice\nOUTRO\tdevice"}, "Há 2 aparelhos"), ({"FAKE_DEVICES": ""}, "Nenhum aparelho")):  # fmt: skip
            with self.subTest(text):
                code, out = self.run_tool("--yes", **env)
                self.assertNotEqual(code, 0)
                self.assertIn(text, out)
                self.assertFalse((self.top / "logs").exists())

    def test_recovery_so_roda_o_que_existe_la(self):
        self.assertEqual(self.run_tool("--yes", FAKE_DEVICES="R5CN90ABCDE\trecovery")[0], 0)
        self.assertNotIn("logcat", self.log.read_text())

    def test_acompanha_e_reconecta(self):
        code, out = self.run_tool("--yes", "--follow", "2")
        self.assertEqual(code, 0, out)
        live = (self.result()[0] / "dmesg-ao-vivo.txt").read_text()
        self.assertIn("conexão perdida", live)
        self.assertGreaterEqual(live.count("linha"), 2)

    def test_apelido_nao_pode_ser_serial(self):
        self.assertEqual(self.run_tool("--yes", "--alias", "r5cn90abcde")[0], 2)

    def test_tempo_esgotado(self):
        adb = collect_logs.Adb(str(self.adb), "R5CN90ABCDE")
        os.environ.update(FAKE_LOG=str(self.log), FAKE_HANG="30")
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("FAKE_LOG", "FAKE_HANG")])
        code, out, expired = adb.run(["shell", "logcat -b main"], 1)
        self.assertTrue(expired)
        self.assertIsNone(code)
        self.assertIn(b"imei", out)

    def test_nenhum_comando_escreve(self):
        for name, command, _, _ in collect_logs.COMMANDS:
            with self.subTest(name):
                self.assertIsNone(collect_logs.WRITES.search(command.replace("2>&1", "")), command)
        for bad in ("su -c id", "echo 1 > /x", "getprop; setprop a b", "x | tee y", "am start -W x"):
            self.assertIsNotNone(collect_logs.WRITES.search(bad), bad)


if __name__ == "__main__":
    unittest.main()
