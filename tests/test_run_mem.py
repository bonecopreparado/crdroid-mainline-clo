# SPDX-License-Identifier: Apache-2.0
"""tests/vm/run_mem.py sem QEMU: o disco que a VM confere, a leitura do log e a união dos sorteios."""
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests/vm")]
import run_mem  # noqa: E402


class Mem(unittest.TestCase):
    def test_o_misturador_e_o_mesmo_do_c(self):
        """Se os dois lados divergirem, toda página do disco parece corrompida."""
        body = re.search(r"static uint64_t mix\(uint64_t x\)\n\{.*?\n\}\n", (ROOT / "tests/vm/mem.c").read_text(), re.S).group()
        with tempfile.TemporaryDirectory() as d:
            source = Path(d, "a.c")
            source.write_text(f"#include <stdint.h>\n#include <stdio.h>\n{body}int main(void) {{ for (uint64_t i = 0; i < 9; i++) printf(\"%lu\\n\", mix(i << 32 | i * 77)); }}\n")
            subprocess.run(["cc", "-o", f"{d}/a", source], check=True)
            out = subprocess.run([f"{d}/a"], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual([int(x) for x in out], [run_mem.mix(i << 32 | i * 77) for i in range(9)])

    def test_disco(self):
        seen = {}

        def fake(cmd, **_):
            root = Path(cmd[-1])
            seen.update({p.name: p.stat().st_size for p in root.iterdir()})
            seen["pagina"] = struct.unpack("<Q", (root / "midia3").read_bytes()[4096:4104])[0]

        with tempfile.TemporaryDirectory() as d, mock.patch.object(run_mem, "run", fake):
            run_mem.disk(Path(d), app_mb=1, media_mb=1)
        self.assertEqual(len(seen) - 1, run_mem.APPS + run_mem.MEDIA)
        self.assertEqual(seen["pagina"], run_mem.mix(53 << 32 | 1))

    def test_log(self):
        log = "TEST zram PASS rc=0\nMEDE pswpin-1 10.000 por troca\nMEDE pswpin-2 20.000 por troca\nMEDE pswpin-3 60.000 por troca\nMEDE leitor-p99 5.000 µs\nTEST fim PASS\n"
        tests, values = run_mem.parse(log)
        self.assertTrue(all(t["state"] == "PASS" for t in tests))
        got = run_mem.average(values)
        self.assertEqual(got["pswpin"], {"value": 30.0, "unit": "por troca", "seeds": {"1": 10.0, "2": 20.0, "3": 60.0}})
        self.assertEqual(got["leitor-p99"]["value"], 5.0)
        for bad in ("BUG: KASAN: slab-use-after-free", "WARNING: possible circular", "BUG: Bad page state in process"):
            self.assertEqual({t["name"]: t["state"] for t in run_mem.parse(log + bad)[0]}["sem-oops"], "FAIL")
        self.assertEqual({t["name"]: t["state"] for t in run_mem.parse("")[0]}["fim"], "FAIL")


    def test_comparacao_pareada(self):
        """Oito sorteios para o mesmo lado passam do acaso. Metade para cada lado, não."""
        def values(seeds):
            return {"pswpin": {"value": sum(seeds) / len(seeds), "unit": "", "seeds": dict(zip("12345678", seeds))}, "custo": {"value": 50.0, "unit": ""}}

        old = values([100] * 8)
        self.assertEqual(run_mem.compare(values([90] * 8), old), ["pswpin: 100 → 90 (-10.0%), menor em 8 de 8 sorteios, p=0.008", "custo: 50 → 50 (+0.0%)"])
        self.assertIn("menor em 4 de 8 sorteios, p=1.000", run_mem.compare(values([90, 110] * 4), old)[0])
        self.assertIn("menor em 0 de 0", run_mem.compare(old, old)[0])


if __name__ == "__main__":
    unittest.main()
