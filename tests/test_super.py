# SPDX-License-Identifier: Apache-2.0
"""tools/check_super.py com superblocos mínimos, crus e esparsos."""
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import fixtures  # noqa: E402
from check_super import FORMAT  # noqa: E402

BLOCK = 4096


def erofs(blocks=4, flags=0x3, real=None):
    raw = bytearray(BLOCK * (real or blocks))
    struct.pack_into("<I", raw, 1024, 0xE0F5E1E2)
    raw[1024 + 12] = 12
    struct.pack_into("<I", raw, 1024 + 36, blocks)
    struct.pack_into("<I", raw, 1024 + 80, flags)
    return bytes(raw)


def ext4(blocks=4, real=None):
    raw = bytearray(BLOCK * (real or blocks))
    struct.pack_into("<I", raw, 1024 + 4, blocks)
    struct.pack_into("<I", raw, 1024 + 24, 2)
    struct.pack_into("<H", raw, 1024 + 56, 0xEF53)
    return bytes(raw)


def sparse(raw, blank=0):
    """O conteúdo cru num bloco, seguido de `blank` blocos vazios."""
    n = len(raw) // BLOCK
    head = struct.pack("<IHHHHIIII", 0xED26FF3A, 1, 0, 28, 12, BLOCK, n + blank, 2, 0)
    return head + struct.pack("<HHII", 0xCAC1, 0, n, 12 + len(raw)) + raw + struct.pack("<HHII", 0xCAC3, 0, blank, 12)


class Super(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-super-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        for name, kind in FORMAT.items():
            (self.top / f"{name}.img").write_bytes(erofs() if kind == "erofs" else sparse(ext4()))

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/check_super.py"), "--dir", str(self.top), *args],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def refuse(self, text, name, data):
        with self.subTest(text):
            file = self.top / f"{name}.img"
            saved = file.read_bytes()
            file.write_bytes(data)
            code, out = self.run_tool()
            file.write_bytes(saved)
            self.assertEqual(code, 1, out)
            self.assertIn(text, out)

    def test_conjunto_bom(self):
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)

    def test_defeitos(self):
        self.refuse("esperado erofs", "vendor", ext4())
        self.refuse("esperado ext4", "system", erofs())
        self.refuse("usa dedupe ou fragments", "odm", erofs(flags=0x23))
        self.refuse("imagem cortada", "vendor", erofs(blocks=9, real=4))
        self.refuse("imagem esparsa cortada", "system", sparse(ext4())[:-6])
        self.refuse("bloco esparso fora do arquivo", "system", sparse(ext4())[:5000])
        self.refuse("não é múltiplo de 4096", "vendor", erofs() + b"\0" * 100)
        self.refuse("desconhecido", "vendor", b"\0" * 8192)
        self.refuse("menor que um superbloco", "vendor", b"\0" * 100)

    def test_falta_particao(self):
        (self.top / "odm.img").unlink()
        self.assertIn("faltam imagens: odm", self.run_tool()[1])
        self.assertEqual(self.run_tool("--partial")[0], 0)

    def test_orcamento(self):
        limit = json.loads((ROOT / "research/r8q-sources.json").read_text())["partitions"]["group"]
        others = 6 << 20
        fits = (limit - others) // BLOCK - 4
        (self.top / "product.img").write_bytes(sparse(ext4(blocks=4), blank=fits))
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertIn("sobram 0 MiB", out)
        self.refuse("passa 1048576 bytes", "product", sparse(ext4(blocks=4), blank=fits + 1))

    def table(self, data):
        file = self.top / "tabela"
        file.write_bytes(data)
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/check_super.py"), "--table", str(file)], stdout=subprocess.PIPE)
        return r.returncode, r.stdout.decode()

    def test_tabela_logica(self):
        good = fixtures.super_empty()
        code, out = self.table(good)
        self.assertEqual(code, 0, out)
        self.assertIn("partição vendor_dlkm: 0 bytes em qti_dynamic_partitions", out)
        # No aparelho a tabela vem depois de 4096 bytes livres e de duas geometrias.
        self.assertEqual(self.table(bytes(BLOCK) + good[:BLOCK] * 2 + good[BLOCK:].ljust(1 << 16, b"\0"))[0], 0)

    def test_tabela_logica_ruim(self):
        good = fixtures.super_empty()
        flip = lambda at: good[:at] + bytes([good[at] ^ 1]) + good[at + 1 :]  # noqa: E731
        for text, data in {
            "super de": fixtures.super_empty(size=9126805504), "grupos": fixtures.super_empty(group=9122611200),
            "partições system, vendor": fixtures.super_empty(names=["system", "vendor"]),
            "a geometria não confere": flip(44), "cabeçalho da tabela lógica inválido": flip(BLOCK + 60),
            "a tabela lógica não confere": flip(len(good) - 1), "a tabela lógica não confere ": good[:-1],
            "não há tabela lógica": bytes(9000), "não há tabela lógica ": b"",
        }.items():  # fmt: skip
            with self.subTest(text):
                code, out = self.table(data)
                self.assertEqual(code, 1, out)
                self.assertIn(text.strip(), out)


if __name__ == "__main__":
    unittest.main()
