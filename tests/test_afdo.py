# SPDX-License-Identifier: Apache-2.0
"""tools/afdo.py com um adb, um simpleperf e um create_llvm_prof de mentira."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADB = '''#!/usr/bin/env python3
import gzip, json, os, re, sys
data = json.load(open(os.environ["ESTADO"]))
args = sys.argv[3:] if sys.argv[1:2] == ["-s"] else sys.argv[1:]
line = " ".join(args)
open(os.environ["ESTADO"] + ".log", "a").write(line + "\\n")
if args[0] == "devices":
    print("List of devices attached\\nabc\\tdevice")
elif "getprop" in line:
    print({"ro.product.device": "r8q", "ro.boot.em.model": "SM-G781B", "ro.hardware": "qcom"}.get(line.split()[-1], ""))
elif "id -u" in line:
    print(data["uid"])
elif "config.gz" in line:
    sys.stdout.buffer.write(gzip.compress("".join(f"CONFIG_{n}=y\\n" for n in data["config"]).encode()))
elif "cs_etm" in line:
    print(data["etm"])
elif "simpleperf record" in line:
    sys.exit(data.get("saida", 0))
elif args[0] == "pull":
    open(args[2], "wb").write(b"rastreio")
elif "uname" in line:
    print(data.get("kernel", "7.4.0-teste"))
'''
GOOD = {"uid": 0, "etm": 8, "config": ["AUTOFDO_CLANG", "CORESIGHT", "CORESIGHT_LINK_AND_SINK_TMC", "CORESIGHT_SOURCE_ETM4X"]}


class Afdo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.state, self.out = self.top / "estado.json", self.top / "saida"
        self.program("adb", ADB)
        self.program("simpleperf", '#!/bin/sh\necho "simpleperf $*" >>"$ESTADO.log"\n')
        self.program("autofdo", '#!/bin/sh\necho "autofdo $*" >>"$ESTADO.log"\nfor a; do last=$a; done\necho perfil >"$last"\n')
        self.set()

    def program(self, name, text):
        (self.top / name).write_text(text)
        (self.top / name).chmod(0o755)

    def set(self, **change):
        self.state.write_text(json.dumps(GOOD | change))

    def tool(self, *args):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/afdo.py"), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           env={**os.environ, "ESTADO": str(self.state)})  # fmt: skip
        return r.returncode, r.stdout

    def collect(self, scene, **kw):
        return self.tool("collect", "--alias", kw.get("alias", "r8q-a"), "--scene", scene, "--seconds", kw.get("seconds", 5), "--out", self.out, "--adb", self.top / "adb", "--yes",
                         "--recorder", kw.get("recorder", self.top / "simpleperf"))  # fmt: skip

    def test_o_que_impede(self):
        self.assertEqual(self.tool("check", "--adb", self.top / "adb", "--yes")[0], 0)
        for change, text in (({"uid": 2000}, "adb root"), ({"etm": 0}, "fusível de depuração"), ({"etm": 4}, "4 de 8"), ({"config": []}, "R8Q_GROUPS=afdo-collect")):
            with self.subTest(text):
                self.set(**change)
                code, out = self.tool("check", "--adb", self.top / "adb", "--yes")
                self.assertEqual(code, 1)
                self.assertIn(text, out)
                self.assertEqual(self.collect("jogo")[0], 2)
        self.assertNotIn("simpleperf record", Path(f"{self.state}.log").read_text())

    def test_colhe_e_converte(self):
        for scene in ("cortina", "abrir-apps", "camera"):
            self.assertEqual(self.collect(scene)[0], 0)
        log = Path(f"{self.state}.log").read_text()
        self.assertIn("/data/local/tmp/r8q-simpleperf record -e cs-etm:k -a --duration 5", log)
        self.assertEqual(log.count("rm -f /data/local/tmp/r8q-afdo.data /data/local/tmp/r8q-simpleperf"), 3)
        self.assertEqual(self.collect("camera")[0], 2)  # não sobrescreve
        vmlinux = self.top / "vmlinux"
        vmlinux.write_text("")
        code, out = self.tool("convert", self.out, "--vmlinux", vmlinux, "--simpleperf", self.top / "simpleperf", "--autofdo", self.top / "autofdo", "--out", self.top / "r8q.afdo")
        self.assertEqual(code, 0, out)
        self.assertNotIn("AVISO", out)
        log = Path(f"{self.state}.log").read_text()
        self.assertEqual(log.split("simpleperf inject")[1].count(".data"), 3)
        self.assertIn("--profiler text", log)

    def test_kernels_diferentes_nao_se_misturam(self):
        self.collect("a")
        self.set(kernel="7.4.0-outro")
        self.collect("b")
        code, out = self.tool("convert", self.out, "--vmlinux", self.top / "vmlinux", "--out", self.top / "x")
        self.assertEqual(code, 2)
        self.assertIn("kernels diferentes", out)

    def test_falha_apaga_o_arquivo_do_aparelho(self):
        self.set(saida=1)
        self.assertEqual(self.collect("jogo")[0], 2)
        self.assertIn("rm -f /data/local/tmp/r8q-afdo.data", Path(f"{self.state}.log").read_text())
        self.assertFalse((self.out / "jogo.data").exists())

    def test_limites(self):
        self.assertEqual(self.collect("jogo", seconds=3600)[0], 2)
        self.assertIn("não existe", self.collect("jogo", recorder=self.top / "nada")[1])
        self.assertEqual(self.collect("jogo", alias="r58n1234567")[0], 2)
        self.assertEqual(self.tool("convert", self.top, "--vmlinux", "x", "--out", "y")[0], 2)


if __name__ == "__main__":
    unittest.main()
