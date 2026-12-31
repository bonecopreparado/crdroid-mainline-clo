# SPDX-License-Identifier: Apache-2.0
"""tools/measure.py contra um adb falso. Nenhum aparelho participa.

As respostas seguem ActivityManagerShellCommand, ThermalManagerService, BatteryService,
DisplayInfo e JankTracker do crDroid 17.0.
"""
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import measure  # noqa: E402

PROP = "vendor.powerhal.r8q.launch"
FAKE = '''#!%s
import json, os, sys
args = sys.argv[1:]
state_file = os.environ["FAKE_STATE"]
state = json.load(open(state_file))
if args == ["devices"]:
    print("List of devices attached\\nR5CN90ABCDE\\tdevice")
    sys.exit()
assert args[:3] == ["-s", "R5CN90ABCDE", "shell"], args
command, props = args[3], state["props"]
state["commands"].append(command)
words = command.split()
on = props.get("%s", "") != "false"
if words[0] == "getprop":
    print(props.get(words[1], ""))
elif words[0] == "setprop":
    if state.get("refuse"):
        print("Failed to set property"); json.dump(state, open(state_file, "w")); sys.exit(1)
    props[words[1]] = words[2].strip("'")
elif command == "dumpsys battery":
    print("Current Battery Service state:\\n  temperature: %%d" %% state["temp"].pop(0) if len(state["temp"]) > 1 else "  temperature: %%d" %% state["temp"][0])
elif command == "dumpsys thermalservice":
    print("IsStatusOverride: false\\nThermal Status: %%d" %% state.get("status", 0))
elif command == "dumpsys display":
    print('mBaseDisplayInfo=DisplayInfo{"Built-in Screen", renderFrameRate 120.00001, hasArrSupport false}')
elif command.startswith("am force-stop "):
    pass
elif command.startswith("am start -W -n "):
    state["n"] = state.get("n", 0) + 1
    total = (380 if on else 420) + state["n"] %% 3
    print("Starting: Intent {}\\nStatus: ok\\nLaunchState: %%s\\nActivity: x\\nTotalTime: %%d\\nWaitTime: 999\\nComplete" %% (state.get("launch", "COLD"), total))
elif command.endswith(" reset"):
    pass
elif command.startswith("input swipe "):
    state["frame"] = state.get("frame", 0) + 60
elif command.endswith(" framestats"):
    print("---PROFILEDATA---\\nFlags,FrameTimelineVsyncId,IntendedVsync,FrameCompleted,")
    for n in range(max(0, state["frame"] - 120), state["frame"]):  # o framework guarda 120, com repetição
        begin = n * 8333333
        print("%%d,%%d,%%d,%%d," %% (0, n, begin, begin + (30 if n %% 10 == 9 else 5) * 1000000))
    print("1,0,99,99000000099,\\n---PROFILEDATA---")
else:
    sys.exit("comando inesperado: " + command)
json.dump(state, open(state_file, "w"))
''' % (sys.executable, PROP)  # fmt: skip
ALLOWED = re.compile(rf"getprop [\w.]+|setprop {re.escape(PROP)} '(true|false|)'|dumpsys (battery|thermalservice|display)|"
                     r"am force-stop com\.android\.settings|am start -W -n com\.android\.settings/\.Settings|"
                     r"dumpsys gfxinfo com\.android\.settings (reset|framestats)|input swipe [\d ]+")  # fmt: skip


class Measure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-measure-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.adb, self.state, self.csv = self.top / "adb", self.top / "estado.json", self.top / "medidas.csv"
        self.adb.write_text(FAKE)
        self.adb.chmod(0o755)

    def run_tool(self, *args, props=None, **state):
        props = {"ro.product.device": "r8q", "ro.boot.em.model": "SM-G780G", "ro.build.version.incremental": "r8q.0123456789ab", **(props or {})}
        self.state.write_text(json.dumps({"props": props, "commands": [], "temp": [300], **state}))
        r = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools/measure.py"), "--adb", str(self.adb), "--alias", "r8q-a", "--ambient", "24", "--prop", PROP,
             "--settle", "0", "--cool", "0.3", "--out", str(self.csv), "--yes", *args],
            env={**os.environ, "FAKE_STATE": str(self.state)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        self.after = json.loads(self.state.read_text())
        for command in self.after["commands"]:
            self.assertTrue(ALLOWED.fullmatch(command), command)
        return r.returncode, r.stdout.decode()

    def rows(self):
        with open(self.csv, newline="") as f:
            return list(csv.DictReader(f))

    def bench(self, goal, candidate="performance"):
        return subprocess.run([sys.executable, "-B", str(ROOT / "tools/bench.py"), str(self.csv), "--candidate", candidate, "--goal", goal],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip

    def test_abertura(self):
        code, out = self.run_tool("--pairs", "5", "--repeat", "2")
        self.assertEqual(code, 0, out)
        rows = self.rows()
        self.assertEqual([r["profile"] for r in rows[:4]], ["reference", "performance", "performance", "reference"])
        self.assertEqual({(r["build_sha"], r["refresh_hz"], r["energy_mwh"], r["result"]) for r in rows}, {("0123456789ab", "120", "", "ok")})
        self.assertNotIn("R5CN90ABCDE", self.csv.read_text() + out)
        self.assertEqual(self.after["props"][PROP], "")  # volta ao valor original
        result = self.bench("app-start")
        self.assertEqual(result.returncode, 0, result.stdout.decode())
        # Sem energia medida, nada entra no perfil do dia a dia.
        self.csv.write_text(self.csv.read_text().replace(",performance,", ",daily,"))
        self.assertEqual(self.bench("app-start", "daily").returncode, 3)

    def test_rolagem(self):
        code, out = self.run_tool("--scenario", "scroll", "--pairs", "1", "--repeat", "1", "--min-frames", "200")
        self.assertEqual(code, 0, out)
        self.assertEqual({(r["primary_metric"], r["value"]) for r in self.rows()}, {("frame-p95", "30.000"), ("frame-p99", "30.000")})
        code, out = self.run_tool("--scenario", "scroll", "--pairs", "1", "--repeat", "1", "--min-frames", "2000")
        self.assertIn("são precisos 2000", out)
        self.assertEqual(self.rows()[-1]["result"], "invalid")

    def test_rodada_invalida(self):
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", launch="WARM")
        self.assertEqual((code, {r["result"] for r in self.rows()}), (0, {"invalid"}), out)
        self.assertIn("não a frio", out)

    def test_nao_esfriou(self):
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", temp=[300, 300, 360])
        self.assertEqual(code, 2, out)
        self.assertIn("não esfriou", out)
        self.assertEqual(self.after["props"][PROP], "")
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", status=2)
        self.assertEqual(code, 2, out)

    def test_recusas(self):
        code, out = self.run_tool(refuse=True)
        self.assertEqual(code, 2)
        self.assertIn("precisa de shell root", out)
        for props, message in (
            ({"ro.product.device": "r8s"}, "Exynos"),
            ({"ro.product.device": "beyond1"}, "Nada foi feito"),
            ({"ro.build.version.incremental": "eng.user"}, "não foi feita por tools/build_rom.sh"),
            ({"ro.build.version.incremental": "r8q.0123456789ab-modificado"}, "mudanças sem commit"),
        ):
            with self.subTest(message):
                code, out = self.run_tool(props=props)
                self.assertNotEqual(code, 0)
                self.assertIn(message, out)
                self.assertFalse([c for c in self.after["commands"] if not c.startswith("getprop")])
        for args, message in (
            (("--alias", "r5cn90abcde"), "número de série"),
            (("--prop", "a; reboot"), "caractere inválido"),
            (("--component", "a/b;reboot"), "caractere inválido"),
            (("--on", "$(reboot)"), "valores simples"),
            (("--off", "true"), "diferentes"),
        ):
            with self.subTest(args):
                code, out = self.run_tool(*args)
                self.assertEqual((code, self.after["commands"]), (2, []))
                self.assertIn(message, out)

    def test_quadros(self):
        text = "x\nFlags,IntendedVsync,FrameCompleted,\n0,1000000,9000000,\n8,2000000,99000000,\n0,1000000,9000000,\n---PROFILEDATA---\n0,5,6,\n"
        self.assertEqual(measure.frames(text), {1000000: 8.0})
        self.assertEqual([measure.percentile(range(1, 101), p) for p in (95, 99, 100)], [95, 99, 100])


if __name__ == "__main__":
    unittest.main()
