# SPDX-License-Identifier: Apache-2.0
"""tools/mem_probe.c compilado para esta máquina, com ASan e UBSan, e tools/mem_bench.py com um adb de mentira."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import mem_bench  # noqa: E402

ADB = '''#!/usr/bin/env python3
"""Números de mentira. A CPU escolhe a escala, para cada coluna sair diferente."""
import json, os, re, sys
state = os.environ["ESTADO"]
data = json.load(open(state))
args = sys.argv[1:]
if args[:1] == ["-s"]:
    args = args[2:]
line = " ".join(args)
open(state + ".log", "a").write(line + "\\n")
if args[0] == "devices":
    print("List of devices attached\\nabc\\tdevice")
elif args[0] == "push":
    pass
elif "getprop" in line:
    name = line.split()[-1]
    print({"ro.product.device": "r8q", "ro.boot.em.model": "SM-G781B", "ro.hardware": "qcom"}.get(name, ""))
elif "thermalservice" in line:
    print("Thermal Status: %d" % data.get("calor", 0))
elif m := re.search(r"echo (\\d+) > (\\S+)", line):
    if data.get("sem_root"):
        print("Permission denied"); sys.exit(1)
    data["tetos"][m[2]] = int(m[1])
    json.dump(data, open(state, "w"))
elif m := re.search(r"cat (\\S+scaling_max_freq)", line):
    print(data["tetos"].get(m[1], 2841600))
elif "mem-probe latency" in line:
    cpu, sizes = int(re.search(r"--cpu (\\d)", line)[1]), re.search(r"--sizes (\\S+)", line)[1].split(",")
    print("H kernel 7.4.0-teste\\nC L cpu kib ns_mediana ns_melhor mhz_antes mhz_depois paginas_grandes_kib faltas trocas soma")
    for s in sizes:
        bad = data.get("defeito") and s == "8192"
        print(f"L {cpu} {s} {int(s) ** 0.4 * data['escala'] + cpu:.2f} {int(s) ** 0.4 * data['escala'] + cpu:.2f} 2800 2790 {s if 'thp' in line else 0} 0 1 {'ERRADA' if bad else 'ok'}")
        if bad:
            sys.exit(4)
elif "mem-probe bandwidth" in line:
    print("C B operacao cpus kib_por_cpu mbs_mediana mbs_melhor faltas trocas soma")
    for s in (128, 2048, 65536):
        for op in ("leitura", "escrita", "copia"):
            print(f"B {op} 1 {s} 10000 10100 0 0 ok")
'''


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.dir.name) / "probe"
        subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", cls.binary, ROOT / "tools/mem_probe.c", "-lpthread"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def probe(self, *args):
        r = subprocess.run([self.binary, *map(str, args)], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def test_latencia(self):
        code, out, err = self.probe("latency", "--cpu", 0, "--sizes", "16,1024", "--repeat", 3)
        self.assertEqual(code, 0, err)
        head, rows = mem_bench.parse(out)
        self.assertEqual((head["pedido"], [r["kib"] for r in rows], {r["soma"] for r in rows}), ("4k", [16, 1024], {"ok"}))
        for r in rows:
            self.assertGreaterEqual(r["ns_mediana"], r["ns_melhor"])
            self.assertGreater(r["ns_melhor"], 0.1)
            self.assertTrue(300 < r["mhz_antes"] < 8000, r)  # um relógio de processador, não um múltiplo dele
            self.assertEqual(r["faltas"], 0)

    def test_banda(self):
        code, out, err = self.probe("bandwidth", "--cpus", "0", "--sizes", "64,512", "--repeat", 2, "--pages", "thp")
        self.assertEqual(code, 0, err)
        rows = mem_bench.parse(out)[1]
        self.assertEqual([(r["operacao"], r["kib_por_cpu"]) for r in rows], [(o, k) for k in (64, 512) for o in ("leitura", "escrita", "copia")])
        self.assertTrue(all(r["soma"] == "ok" and r["mbs_melhor"] >= r["mbs_mediana"] > 0 for r in rows))

    def test_um_bit_errado_para_tudo(self):
        for args in (("latency", "--cpu", 0), ("bandwidth", "--cpus", 0)):
            code, out, _ = self.probe(*args, "--sizes", "64,128", "--repeat", 1, "--corrupt", 1)
            self.assertEqual(code, 4)
            self.assertIn("ERRADA", out)
            self.assertNotIn(" 128 ", out)  # não segue para o próximo tamanho

    def test_pedidos_recusados(self):
        for args in (("latency", "--cpu", 0, "--sizes", 100), ("latency", "--cpu", 0, "--sizes", 2), ("latency", "--sizes", 16), ("latency", "--cpu", "0,1", "--sizes", 16),
                     ("bandwidth", "--cpus", 0, "--sizes", 16, "--repeat", 99), ("latency", "--cpu", 0, "--sizes", "16x"), ("escreve",)):  # fmt: skip
            self.assertEqual(self.probe(*args)[0], 2, args)
        self.assertEqual(self.probe("latency", "--cpu", 999, "--sizes", 16)[0], 1)
        self.assertIn("use no máximo um quarto", self.probe("bandwidth", "--cpus", ",".join("0" * 16), "--sizes", 1 << 20)[2])

    def test_so_usa_a_memoria_dele(self):
        source = (ROOT / "tools/mem_probe.c").read_text()
        for bad in ("/dev/", "/sys/", "O_WRONLY", "O_RDWR", "system(", "MAP_FIXED"):
            self.assertNotIn(bad, source)


class Bench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.state, self.out = self.top / "estado.json", self.top / "saida"
        (self.top / "adb").write_text(ADB)
        (self.top / "adb").chmod(0o755)
        self.set()

    def set(self, **change):
        self.state.write_text(json.dumps({"escala": 1.0, "tetos": {}, **change}))

    def tool(self, *args):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/mem_bench.py"), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           env={**os.environ, "ESTADO": str(self.state)})  # fmt: skip
        return r.returncode, r.stdout

    def run_it(self, name, *args):
        return self.tool("run", "--alias", "r8q-a", "--name", name, "--out", self.out, "--adb", self.top / "adb", "--cc", "cc", "--yes", *args)

    def test_coleta_e_comparacao(self):
        self.assertEqual(self.run_it("base")[0], 0)
        self.set(escala=0.8)
        code, out = self.run_it("novo")
        self.assertEqual(code, 0, out)
        data = json.loads((self.out / "novo.json").read_text())
        self.assertEqual((data["state"], len(data["rows"])), ("completo", 3 * 2 * len(mem_bench.SIZES) + 5 * 9))
        self.assertNotIn("abc", json.dumps(data))
        code, out = self.tool("report", self.out / "novo.json", "--base", self.out / "base.json")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"\| CPU 0, Cortex-A55 \| 2,4 \(-19,8%\) \| 5,6 \(-20,0%\)")
        self.assertIn("(+0,0%, no ruído)", out)
        self.assertEqual(self.run_it("novo")[0], 2)  # não sobrescreve

    def test_teto_so_baixa_e_volta(self):
        code, out = self.run_it("teto", "--limit", "7:1804800")
        self.assertEqual(code, 0, out)
        path = mem_bench.LIMIT.format(7)
        self.assertEqual(json.loads(self.state.read_text())["tetos"], {path: 2841600})
        self.assertIn(f"echo 1804800 > {path}", Path(f"{self.state}.log").read_text())
        self.assertIn("só baixa", self.run_it("alto", "--limit", "7:3091200")[1])
        self.set(sem_root=True)
        self.assertIn("pede shell root", self.run_it("semroot", "--limit", "7:1804800")[1])

    def test_soma_errada_interrompe_e_devolve_o_teto(self):
        self.set(defeito=True)
        code, out = self.run_it("ruim", "--limit", "7:1804800")
        self.assertEqual(code, 4)
        self.assertIn("volte o perfil agora", out)
        self.assertEqual(set(json.loads(self.state.read_text())["tetos"].values()), {2841600})
        data = json.loads((self.out / "ruim.json").read_text())
        self.assertEqual(data["state"], "soma errada")
        self.assertNotIn("bandwidth", Path(f"{self.state}.log").read_text())
        self.assertEqual(self.tool("report", self.out / "ruim.json")[0], 1)

    def test_calor_interrompe(self):
        self.set(calor=3)
        self.assertEqual(self.run_it("quente")[0], 1)
        self.assertEqual(json.loads((self.out / "quente.json").read_text())["state"], "parou por calor")

    def test_nomes(self):
        self.assertEqual(self.tool("run", "--alias", "r58n1234567", "--name", "x", "--out", self.out, "--yes")[0], 2)
        self.assertEqual(self.run_it("Nome Ruim")[0], 2)


if __name__ == "__main__":
    unittest.main()
