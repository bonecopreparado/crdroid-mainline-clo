# SPDX-License-Identifier: Apache-2.0
"""tools/check_modules.py com um SoC inventado de quatro nós."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import fixtures as fx  # noqa: E402

RELEASE = "7.4.0-teste"
FS = "dm-mod.ko dm-verity.ko erofs.ko ext4.ko f2fs.ko"


def tree():
    return {
        "soc@0": {
            "compatible": fx.text("simple-bus"), "phandle": fx.cells(1),
            "ufs@1": {"compatible": fx.text("x,ufs"), "clocks": fx.cells(2, 7), "vcc-supply": fx.cells(3)},
            "clk@2": {"compatible": fx.text("x,clk"), "phandle": fx.cells(2), "#clock-cells": fx.cells(1), "clocks": fx.cells(4)},
            "pmic@3": {"compatible": fx.text("x,pmic"), "ldo": {"phandle": fx.cells(3)}},
            "xo": {"compatible": fx.text("fixed-clock"), "phandle": fx.cells(4), "#clock-cells": fx.cells(0)},
            "cam@9": {"compatible": fx.text("x,cam"), "clocks": fx.cells(2, 1)},
        }
    }  # fmt: skip


class Modules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-mod-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.mods = self.top / "mods"
        self.mods.mkdir()
        self.tree, self.load, self.options = tree(), "clk.ko\n", "options clk rapido=1\n"
        self.deps = "clk.ko: base.ko\nbase.ko:\ncam.ko:\n"
        self.files = {"clk.ko": fx.module(RELEASE) + b"parmtype=rapido:bool\0", "base.ko": fx.module(RELEASE), "cam.ko": fx.module(RELEASE)}
        self.builtin_modinfo = b"ufs.alias=of:N*T*Cx,ufs\0pmic.alias=of:N*T*Cx,pmic\0"

    def run_tool(self, *extra):
        for name, data in self.files.items():
            (self.mods / name).write_bytes(data)
        (self.mods / "modules.dep").write_text(self.deps)
        (self.mods / "modules.alias").write_text("alias of:N*T*Cx,clk clk\nalias of:N*T*Cx,cam cam\n")
        (self.mods / "modules.builtin").write_text(FS.replace(" ", "\n") + "\n")
        (self.mods / "modules.builtin.modinfo").write_bytes(self.builtin_modinfo)
        for name, data in (("image", fx.kernel(RELEASE)), ("dtb", fx.fdt(self.tree)), ("load", self.load.encode()), ("options", self.options.encode())):
            (self.top / name).write_bytes(data)
        r = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools/check_modules.py"), "--modules", str(self.mods), "--storage", "/soc@0/ufs@1", "--verbose",
             *(a for n in ("image", "dtb", "load", "options") for a in (f"--{n}", str(self.top / n))), *extra],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def refuse(self, text):
        code, out = self.run_tool()
        self.assertEqual(code, 1, out)
        self.assertRegex(out, f"FALHA .*{text}")

    def test_conjunto_bom(self):
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertIn("2 com dependências: base.ko clk.ko", out)
        self.assertNotIn("cam@9", out)

    def test_driver_fora_do_primeiro_estagio(self):
        self.load, self.options = "cam.ko\n", ""
        self.refuse("clk@2 .*usa clk, fora do primeiro estágio")

    def test_fornecedor_desligado(self):
        self.tree["soc@0"]["pmic@3"]["status"] = fx.text("disabled")
        self.refuse("pmic@3 está desligado")

    def test_dependencia_ausente(self):
        del self.files["base.ko"]
        self.refuse("base.ko é dependência e não foi instalado")

    def test_modulo_que_nao_existe(self):
        self.load += "sumiu.ko\n"
        self.refuse("sumiu.ko está na lista e não existe")

    def test_mistura_de_kernels(self):
        self.files["cam.ko"] = fx.module("7.4.0-outro")
        self.refuse("vermagic diferentes")

    def test_modulos_de_outro_kernel(self):
        self.files = {n: d.replace(RELEASE.encode(), b"7.3.0-velho") for n, d in self.files.items()}
        self.refuse("o Image é 7.4.0-teste e os módulos são 7.3.0-velho")

    def test_opcao_que_nao_existe(self):
        self.options = "options clk devagar=1\n"
        self.refuse("clk não tem o parâmetro devagar")
        self.options = "options fantasma a=1\n"
        self.refuse("o módulo fantasma não existe")

    def test_modulo_que_sobrou_de_outra_build(self):
        out_dir = self.top / "vendor_dlkm/lib/modules"
        out_dir.mkdir(parents=True)
        for name in self.files:
            (out_dir / name).write_bytes(b"")
        (out_dir / "modules.dep").write_text("".join(f"/vendor_dlkm/lib/modules/{name}:\n" for name in self.files))
        self.assertEqual(self.run_tool("--installed", str(out_dir))[0], 0)
        (out_dir / "antigo.ko").write_bytes(b"")
        code, out = self.run_tool("--installed", str(out_dir))
        self.assertEqual(code, 1, out)
        self.assertIn("módulo de outra build: antigo.ko.", out)

    def test_sem_driver_so_avisa(self):
        self.builtin_modinfo = b"ufs.alias=of:N*T*Cx,ufs\0"
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertRegex(out, "AVISO .*nenhum driver para x,pmic")


if __name__ == "__main__":
    unittest.main()
