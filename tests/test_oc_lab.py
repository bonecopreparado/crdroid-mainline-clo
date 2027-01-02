# SPDX-License-Identifier: Apache-2.0
"""tools/oc_lab.py com um aparelho de mentira: o que é recusado, o que volta e o rótulo de cada caso."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import gpu_opp  # noqa: E402
from test_gpu_opp import Tree, node  # noqa: E402

ADB = '''#!/usr/bin/env python3
"""turbo: arquivo com o ajuste. O coletor de mentira só grava o que ele teria escrito."""
import json, os, re, sys
state = os.environ["ESTADO"]
data = json.load(open(state))
args = sys.argv[3:] if sys.argv[1:2] == ["-s"] else sys.argv[1:]
line = " ".join(args)
open(state + ".log", "a").write(line + "\\n")
def turbo(value=None):
    if value is None:
        return data.get("turbo", "0")
    data["turbo"] = value
    json.dump(data, open(state, "w"))
if args[0] == "devices":
    print("List of devices attached\\nabc\\tdevice")
elif args[0] == "push":
    pass
elif "getprop" in line:
    print({"ro.product.device": "r8q", "ro.boot.em.model": data.get("modelo", "SM-G781B"), "ro.hardware": "qcom"}.get(line.split()[-1], ""))
elif "dumpsys battery" in line:
    print("  temperature: 312")
elif "dmesg" in line:
    print("\\n".join(["hangcheck recover!"] * (data.get("erros", 0) if data.get("rodou") else 0)))
elif "setsid" in line:
    data["rodou"] = True
    turbo("1")
elif "echo 0 >" in line:
    turbo(data.get("preso", "0"))
elif line.startswith("shell cat /sys/bus/platform"):
    print(turbo())
elif re.search(r"r8q-gpu-check \\d+", line):
    bad = data.get("errado") if turbo() == "1" else data.get("errado_sem_turbo")
    print("WRONG mesh: round 3" if bad else "RIGHT: 90 rounds in 30 s")
    sys.exit(4 if bad else 0)
elif line.startswith("shell cat /data/local/tmp/r8q-soc-sampler.txt"):
    print(open(data["coleta"]).read(), end="")
'''


def samples(minutes=11, asked=670, real=669, throttle=None, abort="", ended=True):
    out, base = ["C gpu_cur gpu_max tz_gpu-top-thermal cool_devfreq-3d00000.gpu gpu_real gpu_on"], 10**12
    for s in range(int(minutes * 60) + 1):
        hot = throttle is not None and s >= throttle
        mhz, seen = (525, 524) if hot else (asked, real)
        out.append(f"S {base + s * 10**9} {mhz}000000 {mhz}000000 {60000 + s * 20} {int(hot)} {seen}000000 98")
    out += [f"A {base} {abort}"] if abort else []
    return "\n".join(out + ([f"Z {base}"] if ended else [])) + "\n"


class OcLab(Tree):
    def setUp(self):
        super().setUp()
        self.write(gpu_opp.DTS, "&gpu_opp_table {\n" + node("opp-670000000-1", 670, "NOM_L1", 10944000, 0x1, "\t\tturbo-mode;\n") + "};\n")
        self.state, self.trace, self.out = self.top / "estado.json", self.top / "coleta.txt", self.top / "saida"
        (self.top / "adb").write_text(ADB)
        (self.top / "adb").chmod(0o755)
        (self.top / "prova").write_text("")
        self.device()
        self.trace.write_text(samples())

    def device(self, **change):
        self.state.write_text(json.dumps({"coleta": str(self.trace), **change}))

    def file(self, **change):
        points = [{"hz": m * 10**6, "level": level, "available": True, "turbo": m == 670} for m, level in ((305, 64), (525, 224), (587, 256), (670, 320))]
        data = {"device_alias": "r8q-a", "model": "SM-G781B", "levels": {"gfx": [0, 16, 64, 128, 224, 256, 320, 384]},
                "gpu": {"hz": [m * 10**6 for m in (305, 525, 587)], "limit_hz": 587 * 10**6, "points": points}, **change}  # fmt: skip
        unit = self.top / "unidade.json"
        unit.write_text(json.dumps(data))
        return unit

    def lab(self, unit=None, **kw):
        args = {"alias": "r8q-a", "minutes": 11, "run": kw.pop("run", 1), **kw}
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/oc_lab.py"), "--unit", str(unit or self.file()), "--source", str(self.kernel), "--check", str(self.top / "prova"), "--ambient", "24",
                            "--out", str(self.out), "--adb", str(self.top / "adb"), "--cc", "true", "--yes", "--settle", "0", "--grace", "1", *(x for k, v in args.items() for x in (f"--{k}", str(v)))],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "ESTADO": str(self.state)})  # fmt: skip
        return r.returncode, r.stdout

    def result(self, run=1):
        return json.loads((self.out / f"r8q-a-670mhz-{run:02d}/resultado.json").read_text())

    def test_rotulo_de_cada_caso(self):
        for run, (trace, change, want, code) in enumerate((
            (samples(), {}, "sustentado", 0),
            (samples(minutes=2), {}, "observado", 0),  # curto demais para dizer que sustenta
            (samples(throttle=300), {}, "observado", 0),
            (samples(real=587), {}, "solicitado", 1),  # o firmware não entregou o pedido
            (samples(asked=587, real=586), {}, "bloqueado", 1),
            (samples(), {"errado": True}, "instável", 1),
            (samples(), {"erros": 2}, "instável", 1),
            (samples(abort="bateria a 45 °C"), {}, "instável", 1),
            (samples(ended=False), {}, "instável", 1),
        ), 1):  # fmt: skip
            with self.subTest(want, run=run):
                self.trace.write_text(trace)
                self.device(**change)
                got, out = self.lab(run=run)
                self.assertEqual((got, self.result(run)["label"]), (code, want), out)
                self.assertEqual(self.result(run)["turbo_after"], "0")
        self.assertNotIn("abc", json.dumps(self.result(1)))

    def refused(self, text, **kw):
        code, out = self.lab(**kw)
        self.assertEqual(code, 2, out)
        self.assertIn(text, out)
        log = Path(f"{self.state}.log")
        self.assertNotIn("setsid", log.read_text() if log.exists() else "")

    def test_recusas_antes_de_ligar(self):
        self.refused("Dados de outra unidade não valem", alias="r8q-b")
        self.refused("gfx.lvl termina em 256", unit=self.file(levels={"gfx": [0, 64, 128, 224, 256]}))
        self.refused("falta medir", unit=self.file(levels={}))
        self.refused("0 pontos turbo", unit=self.file(gpu={"hz": [305 * 10**6], "points": []}))
        self.device(modelo="SM-G780G")
        self.refused("o modelo não é o do arquivo")
        self.device(turbo="1")
        self.refused("não li 0 em turbo")
        self.device(errado_sem_turbo=True)
        self.refused("a prova falhou sem turbo")

    def test_ponto_sem_tensao_documentada_nunca_liga(self):
        """Nem se alguém puser 905 MHz na tabela do kernel e o aparelho aceitar."""
        self.write(gpu_opp.DTS, "&gpu_opp_table {\n" + node("opp-905000000", 905, "TURBO_L1", 10944000, 0x1, "\t\tturbo-mode;\n") + "};\n")
        points = [{"hz": m * 10**6, "level": level, "available": True, "turbo": m == 905} for m, level in ((305, 64), (525, 224), (587, 256), (905, 416))]
        unit = self.file(levels={"gfx": [0, 64, 128, 224, 256, 320, 384, 416]}, gpu={"hz": [m * 10**6 for m in (305, 525, 587)], "points": points})
        self.refused("ninguém documentou a tensão de 905 MHz", unit=unit)

    def test_turbo_preso_avisa(self):
        self.device(preso="1")
        code, out = self.lab()
        self.assertEqual(code, 1)
        self.assertIn("Reinicie o aparelho agora", out)


if __name__ == "__main__":
    unittest.main()
