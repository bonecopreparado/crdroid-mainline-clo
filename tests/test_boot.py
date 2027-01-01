# SPDX-License-Identifier: Apache-2.0
"""tools/check_boot.py: uma imagem boa passa e cada defeito conhecido reprova."""
import contextlib
import io
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import check_boot  # noqa: E402
import fixtures as fx  # noqa: E402


class Boot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-boot-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        (self.top / "load").write_text("a.ko\n")

    def check(self, boot=None, dtbo=None, *extra, recovery=None):
        argv = ["check_boot.py", "--load", str(self.top / "load"), *extra]
        for flag, data in (("--boot", boot), ("--dtbo", dtbo), ("--recovery", recovery)):
            if data is not None:
                (self.top / flag).write_bytes(data)
                argv += [flag, str(self.top / flag)]
        saved, sys.argv = sys.argv, argv
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = check_boot.main()
        finally:
            sys.argv = saved
        return code, out.getvalue()

    def refuse(self, text, boot=None, dtbo=None, recovery=None):
        with self.subTest(text):
            code, out = self.check(boot, dtbo, recovery=recovery)
            self.assertEqual(code, 1, out)
            self.assertRegex(out, f"FALHA .*{text}")

    def test_imagem_boa(self):
        code, out = self.check(fx.boot(), fx.dtbo(fx.overlay_tree()))
        self.assertEqual(code, 0, out)
        if shutil.which("fdtoverlay"):
            self.assertIn("aplica no DTB", out)

    def test_cabecalho(self):
        self.refuse("header v4", fx.boot(version=4))
        self.refuse("página de 2048", fx.boot(page=2048))
        self.refuse("não é uma imagem", b"\0" * 8192)
        self.refuse("passa do fim", fx.boot()[:9000])
        self.refuse("DTB em 0x1f00000", fx.boot(dtb_addr=0x1000000))
        self.refuse("SHA-1", fx.boot(bad_id=True))
        self.refuse("cabem na partição", fx.boot() + b"\0" * (67108864))

    def test_kernel(self):
        self.refuse("sem compressão", fx.boot(image=b"\x1f\x8b" + b"\0" * 4096))
        self.refuse("termina antes do DTB", fx.boot(image=fx.kernel(image_size=0x1F00000)))

    def test_cmdline(self):
        self.refuse("cmdline de 512", fx.boot(cmdline=fx.CMDLINE + " x" + "=" * 600))
        self.refuse("extra_cmdline", fx.boot(extra=b"quiet"))
        self.refuse("androidboot.hardware=r8q", fx.boot(cmdline="panic=30"))
        self.refuse("boot_devices", fx.boot(cmdline=fx.CMDLINE.replace("1d84000", "1d00000")))
        self.refuse("sem parâmetros de laboratório", fx.boot(cmdline=fx.CMDLINE + " androidboot.selinux=permissive"))

    def test_laboratorio_so_com_a_opcao(self):
        code, out = self.check(fx.boot(cmdline=fx.CMDLINE + " androidboot.console=ttyMSM0"), None, "--lab")
        self.assertEqual(code, 0, out)
        self.assertIn("AVISO", out)

    def test_dtb(self):
        for change, text in (
            (lambda t: t.pop("__symbols__"), "__symbols__"),
            (lambda t: t["__symbols__"].update(soc=fx.text("/outro")), "__symbols__"),
            (lambda t: t.update(compatible=fx.text("samsung,x1q")), "samsung,r8q"),
            (lambda t: t.pop("qcom,msm-id"), "msm-id"),
            (lambda t: t.pop("qcom,board-id"), "board-id"),
        ):
            tree = fx.dtb_tree()
            change(tree)
            self.refuse(text, fx.boot(tree=tree))

    def test_pedido_de_recovery(self):
        for change in (lambda pon: pon.clear(), lambda pon: pon.update({"mode-recovery": fx.cells(2)})):
            tree = fx.dtb_tree()
            change(tree["soc@0"]["spmi@c440000"]["pmic@0"]["pon@800"])
            self.refuse("DTB diz como pedir o recovery ao bootloader", fx.boot(tree=tree))

    def test_memoria_do_firmware(self):
        none = {"no-map": b""}
        for change, text in (
            (lambda m: m.clear(), "hipervisor em 0x80000000, .*TIMA em 0xb0100000, imagem do bootloader na tela em 0x9c000000"),
            (lambda m: m.update(baixa=fx.memory(0x80000000, 0x88300000, **none)), "memória do firmware reservada no DTB: TrustZone em 0x80b00000\n"),
            (lambda m: m["coprocessadores"].pop("no-map"), "coprocessadores em 0x89200000, CDSP seguro em 0x90400000\n"),
            (lambda m: m["samsung"].update(status=fx.text("disabled")), "ramoops em 0x9fa00000"),
        ):
            tree = fx.dtb_tree()
            change(tree["reserved-memory"])
            self.refuse(text, fx.boot(tree=tree))

    def test_memoria_dividida_em_duas_faixas(self):
        tree = fx.dtb_tree()
        tree["reserved-memory"].update({"b": fx.memory(0x82000000, 0x88400000, **{"no-map": b""}), "baixa": fx.memory(0x80000000, 0x82000000, **{"no-map": b""})})
        code, out = self.check(fx.boot(tree=tree))
        self.assertEqual(code, 0, out)

    def test_ramdisk(self):
        self.refuse("LZ4 legado", fx.boot().replace(b"\x02\x21\x4c\x18", b"\x04\x22\x4d\x18"))
        for change, text in (
            (lambda f: f.pop("init"), "init no ramdisk"),
            (lambda f: f.pop("first_stage_ramdisk/fstab.r8q"), "fstab"),
            (lambda f: f.pop("lib/modules/a.ko"), "faltam a.ko"),
            (lambda f: f.pop("lib/modules/b.ko"), "faltam b.ko"),
            (lambda f: f.pop("lib/modules/modules.dep"), "faltam modules.dep"),
            (lambda f: f.update({"lib/modules/b.ko": fx.module("7.4.0-outra")}), "mesmo kernel"),
        ):
            files = dict(fx.RAMDISK)
            change(files)
            self.refuse(text, fx.boot(ramdisk=files))

    def test_dtbo(self):
        self.refuse("está zerado", dtbo=b"\0" * 4096)
        self.refuse("assinatura", dtbo=b"\1" * 4096)
        self.refuse("menor que o cabeçalho", dtbo=b"\xd7\xb7\xab\x1e")
        self.refuse("fora da tabela|estrutura|tabela v0", dtbo=fx.dtbo(fx.overlay_tree())[:200].ljust(4096, b"\0"))
        self.refuse("tabela v0 com 0", dtbo=fx.dtbo())
        self.refuse("cabem nas duas", dtbo=fx.dtbo(fx.overlay_tree(), size=9 << 20))
        for change, text in (
            (lambda t: t.update({"qcom,board-id": fx.cells(9, 0)}), "board-id"),
            (lambda t: t.update({"dtbo-version": fx.cells(1)}), "dtbo-version"),
            (lambda t: t.pop("__fixups__"), "alvos"),
        ):
            tree = fx.overlay_tree()
            change(tree)
            self.refuse(text, dtbo=fx.dtbo(tree))

    def test_recovery_leva_o_proprio_overlay(self):
        good = fx.dtbo(fx.overlay_tree())
        code, out = self.check(fx.boot(), good, recovery=fx.boot(overlay=good))
        self.assertEqual(code, 0, out)
        self.assertIn("recovery: tabela v0 com 1 overlay", out)
        self.refuse("leva o próprio overlay", recovery=fx.boot())
        self.refuse("recovery: overlay 0 com board-id", recovery=fx.boot(overlay=fx.dtbo({**fx.overlay_tree(), "qcom,board-id": fx.cells(8, 3)})))
        self.refuse("recovery: o cabeçalho põe o overlay em", recovery=fx.boot(overlay=good, overlay_at=4096))
        self.refuse("recovery: o arquivo está zerado", recovery=fx.boot(overlay=bytes(4096)))

    def test_overlay_com_simbolo_que_o_dtb_nao_tem(self):
        tree = fx.overlay_tree()
        tree["__fixups__"]["ufs_mem_hc"] = fx.text("/fragment@0:target:0")
        self.refuse("símbolos que existem.*ufs_mem_hc", fx.boot(), fx.dtbo(tree))
        base = fx.dtb_tree()
        base["soc@0"].pop("phandle")
        self.refuse("com phandle: soc", fx.boot(tree=base), fx.dtbo(fx.overlay_tree()))

    def test_lz4(self):
        data = b"abcabcabcabc" * 500 + bytes(range(256)) * 20
        self.assertEqual(check_boot.unlz4(fx.lz4(data)), data)
        with self.assertRaises(ValueError):
            check_boot.unlz4(fx.lz4(data)[:-3])
        with self.assertRaises(ValueError):
            check_boot.unlz4(b"\x02\x21\x4c\x18" + struct.pack("<I", 4) + b"\x04\x00\x00\x00")
        if shutil.which("lz4"):
            packed = subprocess.run(["lz4", "-l", "-q", "-c"], input=data, stdout=subprocess.PIPE, check=True).stdout
            self.assertLess(len(packed), len(data) // 5)
            self.assertEqual(check_boot.unlz4(packed), data)


if __name__ == "__main__":
    unittest.main()
