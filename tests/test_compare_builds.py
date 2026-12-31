# SPDX-License-Identifier: Apache-2.0
"""tools/compare_builds.py com duas saídas de kernel inventadas."""
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def note(n):
    return struct.pack("<III", 4, 20, 3) + b"GNU\0" + bytes([n]) * 20


def elf(sections):
    names, body, headers = b"\0", b"", [bytes(64)]
    for name, data in [*sections.items(), (".shstrtab", None)]:
        at = len(names)
        names += name.encode() + b"\0"
        data = names if data is None else data
        headers.append(struct.pack("<IIQQQQIIQQ", at, 3 if data is names else 1, 0, 0, 64 + len(body), len(data), 0, 0, 1, 0))
        body += data
    head = b"\x7fELF\x02\x01\x01" + bytes(9) + struct.pack("<HHIQQQIHHHHHH", 1, 183, 1, 0, 0, 64 + len(body), 0, 64, 0, 0, 64, len(headers), len(headers) - 1)
    return head + body + b"".join(headers)


class CompareBuilds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-cmp-")
        self.addCleanup(tmp.cleanup)
        self.dirs = [Path(tmp.name) / d for d in "ab"]
        for n, d in enumerate(self.dirs):
            self.write(d, n)

    def write(self, d, n, date="Thu Dec 31 2026", text=b"codigo", symbols="x"):
        (d / "arch/arm64/boot/dts/qcom").mkdir(parents=True, exist_ok=True)
        (d / "drivers").mkdir(exist_ok=True)
        (d / "arch/arm64/boot/Image").write_bytes(b"MZ" + note(n) + f"Linux version 7.4.0 #1 {date}\n".encode() + bytes(8))
        (d / "arch/arm64/boot/dts/qcom/r8q.dtb").write_bytes(b"dtb")
        for name in (".config", "System.map", "Module.symvers", "modules.builtin", "modules.order"):
            (d / name).write_text(symbols)
        (d / "drivers/a.ko").write_bytes(elf({".note.gnu.build-id": note(n), ".text": text, ".debug_info": b"/pasta/%d" % n}))

    def run_tool(self):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/compare_builds.py"), *map(str, self.dirs)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return r.returncode, r.stdout.decode()

    def test_so_a_pasta_mudou(self):
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertIn("Image: só os 1 build IDs", out)
        self.assertIn("1 módulos: só build ID e debug", out)

    def test_diferencas_reais(self):
        for change, text in (
            ({"date": "Fri Jan 01 2027"}, "data diferentes no texto do kernel"),
            ({"text": b"outro!"}, "drivers/a.ko: .text"),
            ({"symbols": "y"}, "System.map: diferente"),
        ):
            with self.subTest(text):
                self.write(self.dirs[1], 1, **change)
                code, out = self.run_tool()
                self.assertEqual(code, 1, out)
                self.assertIn(text, out)

    def test_modulo_so_em_um_lado(self):
        (self.dirs[0] / "drivers/b.ko").write_bytes(elf({".text": b"x"}))
        self.assertIn("drivers/b.ko: só em um lado", self.run_tool()[1])

    def test_saida_incompleta(self):
        (self.dirs[0] / "arch/arm64/boot/Image").unlink()
        self.assertEqual(self.run_tool()[0], 2)


if __name__ == "__main__":
    unittest.main()
