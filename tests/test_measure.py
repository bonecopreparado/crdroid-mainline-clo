# SPDX-License-Identifier: Apache-2.0
"""tools/measure.py contra um adb falso. Nenhum aparelho participa.

As respostas seguem ActivityManagerShellCommand, ThermalManagerService, BatteryService,
DisplayInfo e JankTracker do crDroid 17.0.
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import measure  # noqa: E402

PROP = "vendor.powerhal.r8q.launch"
LIMIT = "/sys/module/governor_adreno_tz/parameters/busy_percent_max"
DISK = "/sys/block/sda/queue/scheduler"
BLUR = "disable_window_blurs"
BOOST = "/sys/module/msm/parameters/bw_boost"
RAMP = measure.RAMPUP.split()
PROBE = "/data/local/tmp/r8q-disk-probe"
FAKE = '''#!%s
import json, os, sys
args = sys.argv[1:]
state_file = os.environ["FAKE_STATE"]
state = json.load(open(state_file))
if args == ["devices"]:
    print("List of devices attached\\nR5CN90ABCDE\\tdevice")
    sys.exit()
if args[:3] == ["-s", "R5CN90ABCDE", "push"]:
    assert os.path.getsize(args[3]) and args[4] == "%s", args
    sys.exit()
assert args[:3] == ["-s", "R5CN90ABCDE", "shell"], args
command, props, nodes = args[3], state["props"], state["nodes"]
state["commands"].append(command)
words = command.split()
on = props.get("%s", "") != "false"
if words[0] == "getprop":
    print(props.get(words[1], ""))
elif words[0] == "setprop":
    if state.get("refuse"):
        print("Failed to set property"); json.dump(state, open(state_file, "w")); sys.exit(1)
    props[words[1]] = words[2].strip("'")
elif words[0] == "cat" and set(words[1:]) <= set(nodes):
    for value in (nodes[w] for w in words[1:]):
        print(value if value.isdigit() or value in "YN" else "none " + " ".join("[%%s]" %% s if s == value else s for s in ("mq-deadline", "kyber", "bfq")))
elif words[0] == "echo" and words[2] == ">" and words[3] in nodes:
    if state.get("refuse"):
        print("Permission denied"); json.dump(state, open(state_file, "w")); sys.exit(1)
    for part in command.split(" && "):
        _, value, _, node = part.split()
        nodes[node] = {"1": "Y", "0": "N"}[value] if nodes[node] in "YN" else value
elif command == "dumpsys package com.android.settings":
    print("Packages:\\n    versionCode=37 minSdk=37\\n    versionName=17 (r8q)\\n")
elif command == "wm size":
    print("Physical size: 1080x2400" + ("\\nOverride size: 720x1600" if state.get("small") else ""))
elif command == "settings get system screen_brightness":
    print(128)
elif words[:3] == ["settings", "get", "global"]:
    print(state["settings"].get(words[3], "null"))
elif words[:3] == ["settings", "put", "global"]:
    state["settings"][words[3]] = words[4]
elif words[:3] == ["settings", "delete", "global"]:
    state["settings"].pop(words[3], None)
elif command == "dumpsys SurfaceFlinger --timestats -clear":
    state["shade"] = 0
elif command in ("cmd statusbar expand-notifications", "cmd statusbar collapse"):
    state["shade"] += 60
elif command == "dumpsys SurfaceFlinger --timestats -dump -maxlayers 0":
    total = state["shade"]
    print("SurfaceFlinger TimeStats:\\nLegacy stats are as follows:\\nstatsStart = 1\\ntotalFrames = %%d\\nmissedFrames = %%d\\n"
          "clientCompositionFrames = 9\\n\\ntotalTimelineFrames = 7" %% (total, total // (2 if nodes["%s"] == "100" else 10)))
elif command == "dumpsys battery":
    print("Current Battery Service state:\\n  AC powered: false\\n  USB powered: %%s\\n  level: 80\\n  temperature: %%d"
          %% (str(not state.get("unplugged")).lower(), state["temp"].pop(0) if len(state["temp"]) > 1 else state["temp"][0]))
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
elif command.endswith(" reset") or words[0] == "rm":
    pass
elif words[0] == "chmod":
    fast = nodes["%s"] == "kyber"
    print("disk-read read-4k-p50 ms 0.1000\\ndisk-fsync write-4k-p50 ms 0.5000\\n"
          "disk-busy read-4k-p99 ms %%s\\ndisk-busy-write write-512k MB/s %%s" %% (2 if fast else 9, 400 if fast else 500))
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
''' % (sys.executable, PROBE, PROP, LIMIT, DISK)  # fmt: skip
ALLOWED = re.compile(rf"getprop [\w.]+|setprop {re.escape(PROP)} '(true|false|)'|dumpsys (battery|thermalservice|display)|"
                     r"am force-stop com\.android\.settings|am start -W -n com\.android\.settings/\.Settings|"
                     r"dumpsys gfxinfo com\.android\.settings (reset|framestats)|input swipe [\d ]+|"
                     rf"cat ({LIMIT}|{DISK})|echo (50|100|70) > {LIMIT}|echo (kyber|mq-deadline|bfq) > {DISK}|"
                     rf"cat ({' '.join(RAMP)}|{BOOST})|{' && '.join(rf'echo (?:0|16000) > {p}' for p in RAMP)}|echo [01] > {BOOST}|"
                     r"dumpsys package com\.android\.settings|wm size|settings get system screen_brightness|"
                     rf"chmod 755 {PROBE} && {PROBE} {PROBE}\.dat 256 2|rm -f {PROBE} {PROBE}\.dat|"
                     rf"settings (get global {BLUR}|put global {BLUR} [01]|delete global {BLUR})|"
                     r"dumpsys SurfaceFlinger --timestats (-clear|-dump -maxlayers 0)|cmd statusbar (expand-notifications|collapse)")  # fmt: skip


class Measure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-measure-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.adb, self.state, self.csv = self.top / "adb", self.top / "estado.json", self.top / "medidas.csv"
        self.adb.write_text(FAKE)
        self.adb.chmod(0o755)

    def run_tool(self, *args, props=None, option=("--prop", PROP), **state):
        props = {"ro.product.device": "r8q", "ro.boot.em.model": "SM-G780G", "ro.build.version.incremental": "r8q.0123456789ab.fedcba987654", **(props or {})}
        self.state.write_text(json.dumps({"props": props, "nodes": {LIMIT: "50", DISK: "bfq", BOOST: "N", **dict.fromkeys(RAMP, "0")}, "settings": {}, "commands": [], "temp": [300], **state}))
        r = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools/measure.py"), "--adb", str(self.adb), "--alias", "r8q-a", "--ambient", "24", *option,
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
        self.assertEqual({(r["build_sha"], r["refresh_hz"], r["energy_mwh"], r["result"]) for r in rows}, {("0123456789abfedcba987654", "120", "", "ok")})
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

    def test_cortina_e_piso_da_gpu(self):
        code, out = self.run_tool("--scenario", "shade", "--pairs", "5", "--repeat", "2", option=("--option", "gpu-load-limit"))
        self.assertEqual(code, 0, out)
        self.assertEqual({(r["profile"], r["primary_metric"], r["unit"], round(float(r["value"]))) for r in self.rows()},
                         {("reference", "missed-frames", "jank_pct", 50), ("performance", "missed-frames", "jank_pct", 10)})  # fmt: skip
        self.assertEqual(self.after["nodes"][LIMIT], "50")
        self.assertIn(f"echo 100 > {LIMIT}", self.after["commands"])
        self.assertEqual(self.bench("shade").returncode, 0)
        code, out = self.run_tool("--scenario", "shade", "--pairs", "1", "--repeat", "1", "--min-frames", "2000", option=("--option", "gpu-load-limit"))
        self.assertIn("são precisos 2000", out)

    def test_escalonador_do_disco(self):
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", option=("--option", "io-scheduler"))
        self.assertEqual(code, 0, out)
        writes = [c for c in self.after["commands"] if c.startswith("echo")]
        # A última linha devolve o valor que o aparelho tinha.
        self.assertEqual(writes, [f"echo {v} > {DISK}" for v in ("mq-deadline", "kyber", "bfq")])
        code, out = self.run_tool(refuse=True, option=("--option", "io-scheduler"))
        self.assertEqual((code, self.after["nodes"][DISK]), (2, "bfq"))
        self.assertIn("precisa de shell root", out)

    def test_escolha_marcada(self):
        """Há arquivos que listam todas as escolhas e marcam a atual, com colchetes ou parênteses."""
        device = measure.Device.__new__(measure.Device)
        for text, want in (("none [mq-deadline] kyber", "mq-deadline"), ("(full) lazy ", "full"), ("full (lazy) ", "lazy"), ("51\n51\n51", "51"), ("Y", "1")):
            device.shell = lambda *_, answer=text: answer
            self.assertEqual(device.get("preempt"), want)

    def test_condicoes_do_par(self):
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", "--cooling", "ventoinha", small=True)
        self.assertEqual(code, 0, out)
        self.assertEqual({k: v for k, v in self.rows()[0].items() if k in measure.EXTRA},
                         {"position": "1", "app_version": "17", "resolution": "720x1600", "brightness": "128", "power_source": "usb", "cooling": "ventoinha",
                          "battery_pct": "80"})  # fmt: skip
        self.assertEqual([r["position"] for r in self.rows()], ["1", "2"])

    def test_opcao_em_todos_os_nucleos(self):
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", option=("--option", "cpu-rampup"))
        self.assertEqual(code, 0, out)
        writes = [c for c in self.after["commands"] if c.startswith("echo")]
        self.assertEqual([c.split()[1] for c in writes], ["0", "16000", "0"])
        self.assertTrue(all(c.count(" > ") == 3 for c in writes))
        nodes = {LIMIT: "50", DISK: "bfq", BOOST: "N", RAMP[0]: "0", RAMP[1]: "8000", RAMP[2]: "0"}
        code, out = self.run_tool("--pairs", "1", nodes=nodes, option=("--option", "cpu-rampup"))
        self.assertEqual(code, 2)
        self.assertIn("diferente entre os núcleos", out)

    def test_chave_que_o_kernel_mostra_como_letra(self):
        code, out = self.run_tool("--pairs", "1", "--repeat", "1", option=("--option", "gpu-bw-boost"))
        self.assertEqual((code, self.after["nodes"][BOOST]), (0, "N"), out)
        self.assertEqual([c for c in self.after["commands"] if c.startswith("echo")], [f"echo {v} > {BOOST}" for v in "010"])

    def test_referencia_contra_ela_mesma(self):
        code, out = self.run_tool("--pairs", "3", "--repeat", "1", "--aa", "--first-run", "101", option=("--option", "cpu-rampup"))
        self.assertEqual(code, 0, out)
        self.assertEqual({r["profile"] for r in self.rows()}, {"reference", "reference-aa"})
        self.assertEqual({c.split()[1] for c in self.after["commands"] if c.startswith("echo")}, {"0"})
        code, out = self.run_tool("--pairs", "5", "--repeat", "2")
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/bench.py"), str(self.csv), "--candidate", "performance", "--goal", "app-start",
                                 "--aa", "reference-aa"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stdout.decode())
        self.assertNotIn("sem par", result.stdout.decode())

    def test_nao_mistura_formatos(self):
        self.csv.write_text("build_sha,profile\n")
        code, out = self.run_tool("--pairs", "1", "--repeat", "1")
        self.assertEqual((code, self.csv.read_text()), (2, "build_sha,profile\n"))
        self.assertIn("versão antiga", out)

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
            (("--option", "io-scheduler"), "not allowed with"),
        ):
            with self.subTest(args):
                code, out = self.run_tool(*args)
                self.assertEqual((code, self.after["commands"]), (2, []))
                self.assertIn(message, out)

    def test_disco(self):
        cc = self.top / "cc"
        cc.write_text('#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\necho binario > "$2"\n')
        cc.chmod(0o755)
        code, out = self.run_tool("--scenario", "disk", "--pairs", "5", "--cc", str(cc), option=("--option", "io-scheduler"))
        self.assertEqual(code, 0, out)
        self.assertEqual([r["scenario"] for r in self.rows()[:4]], ["disk-read", "disk-fsync", "disk-busy", "disk-busy-write"])
        self.assertEqual(self.after["commands"].count(f"rm -f {PROBE} {PROBE}.dat"), 10)
        # A leitura melhora, mas à custa de gravar 20% mais devagar. Isso não passa.
        result = self.bench("disk-busy")
        self.assertEqual(result.returncode, 1, result.stdout.decode())
        self.assertIn("disk-busy-write/write-512k: piora de -20.0%", result.stdout.decode())
        code, out = self.run_tool("--scenario", "disk", "--cc", "/nao/existe", option=("--option", "io-scheduler"))
        self.assertEqual((code, self.after["nodes"][DISK]), (2, "bfq"))
        self.assertIn("não compilei", out)

    def test_programa_do_disco(self):
        """O disk_probe.c de verdade, neste computador, com um arquivo pequeno."""
        cc = shutil.which("cc") or shutil.which("gcc")
        if not cc:
            self.skipTest("sem compilador C")
        probe, data = self.top / "probe", self.top / "dados"
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror", "-pthread", "-o", probe, ROOT / "tools/disk_probe.c"], check=True)
        run = lambda *args: subprocess.run([probe, *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: E731
        r = run(data, 4, 1)
        if b"Invalid argument" in r.stderr:
            self.skipTest("este sistema de arquivos não aceita O_DIRECT")
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        rows = [line.split() for line in r.stdout.decode().splitlines()]
        self.assertEqual([(s, u) for s, _, u, _ in rows], [("disk-read", "ms"), ("disk-fsync", "ms"), ("disk-busy", "ms"), ("disk-busy-write", "MB/s")])
        self.assertTrue(all(float(v) > 0 for *_, v in rows), rows)
        self.assertFalse(data.exists())
        data.write_text("de outra pessoa")
        self.assertEqual(run(data, 4, 1).returncode, 1)
        self.assertEqual(data.read_text(), "de outra pessoa")
        self.assertEqual(run(data).returncode, 2)

    def test_desfoque_volta_a_nao_ter_valor(self):
        code, out = self.run_tool("--scenario", "shade", "--pairs", "1", option=("--option", "window-blur"))
        self.assertEqual((code, [c for c in self.after["commands"] if c.startswith("settings")]), (2, []))
        self.assertIn("Compile com o grupo blur", out)
        code, out = self.run_tool("--scenario", "shade", "--pairs", "1", "--repeat", "2", option=("--option", "window-blur"), props={measure.HAS_BLUR: "1"})
        self.assertEqual(code, 0, out)
        writes = [c for c in self.after["commands"] if c.startswith("settings") and " get " not in c]
        self.assertEqual(writes, [f"settings put global {BLUR} 1", f"settings put global {BLUR} 0", f"settings delete global {BLUR}"])
        self.assertEqual(self.after["settings"], {})

    def test_so_as_opcoes_da_lista(self):
        for node in ("/sys/class/power_supply/battery/voltage_max", "/proc/sysrq-trigger"):
            code, out = self.run_tool(option=("--option", node))
            self.assertEqual((code, self.after["commands"]), (2, []))
            self.assertIn("invalid choice", out)

    def test_quadros(self):
        text = "x\nFlags,IntendedVsync,FrameCompleted,\n0,1000000,9000000,\n8,2000000,99000000,\n0,1000000,9000000,\n---PROFILEDATA---\n0,5,6,\n"
        self.assertEqual(measure.frames(text), {1000000: 8.0})
        self.assertEqual([measure.percentile(range(1, 101), p) for p in (95, 99, 100)], [95, 99, 100])


if __name__ == "__main__":
    unittest.main()
