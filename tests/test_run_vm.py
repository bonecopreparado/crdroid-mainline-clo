# SPDX-License-Identifier: Apache-2.0
"""O veredito da VM sai do texto do console. Um defeito não pode passar por falta de quem o leia."""
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "vm"))
import run_vm  # noqa: E402

GOOD = """\
[    0.000000] KASLR enabled
[    0.000000] Unknown kernel command line parameters "androidboot.hardware=r8q", will be passed to user space.
[    1.000000] WARNING: Unprivileged eBPF is enabled, data leaks possible via Spectre v2 BHB attacks!
TEST usb-uevent PASS ok
TEST modulo-crc RECUSADO rc=-22
TEST fim PASS
"""
PHONE = """\
[    0.000000] ignoring all-zero rng-seed
[    0.000000] KASLR disabled due to lack of seed
[    2.000000] Kernel panic - not syncing: Oops - BUG: Fatal exception
[    2.100000] Rebooting in 1 seconds..
TEST console-no-recovery-da-samsung PASS ok
TEST log-no-recovery-da-samsung PASS ok
TEST log-da-queda PASS ok
TEST console-da-queda PASS ok
TEST pedido-de-recovery-usado-uma-vez PASS ok
TEST pedido-de-recovery-chega-ao-bootloader PASS ok
"""
IRQ = "[    9.0] WARNING: fs/proc/generic.c:742 at remove_proc_entry+0xa4/0x268, CPU#1: init/1\n"


def states(mode, log, timed_out=False, debug=False):
    return {r["name"]: r["state"] for r in run_vm.judge(mode, log, timed_out, run_vm.MODULES, debug)}


class Judge(unittest.TestCase):
    def test_boot_bom_passa(self):
        self.assertEqual(set(states("funcional", GOOD).values()), {"PASS"})
        self.assertEqual(set(states("queda", PHONE).values()), {"PASS"})

    def test_parada_antes_do_fim_reprova(self):
        self.assertEqual(states("funcional", GOOD.replace("TEST fim PASS\n", ""))["fim-funcional"], "FAIL")

    def test_modulo_de_outra_build_aceito_reprova(self):
        self.assertEqual(states("funcional", GOOD.replace("RECUSADO", "CARREGADO"))["modulo-crc"], "FAIL")

    def test_avisos_do_kernel_reprovam(self):
        for line in ("BUG: KASAN: double-free in x", "WARNING: possible circular locking dependency detected",
                     "Internal error: Oops - BUG: 0", "CFI failure at x", "ODEBUG: WARNING: lib/debugobjects.c:1 at y"):  # fmt: skip
            for debug in (False, True):
                with self.subTest(line=line, debug=debug):
                    self.assertEqual(states("funcional", GOOD + f"[ 3.0] {line}\n", debug=debug)["sem-oops"], "FAIL")

    def test_aviso_conhecido_so_e_aceito_com_a_memoria_negada(self):
        self.assertEqual(states("funcional", GOOD + IRQ)["sem-oops"], "FAIL")
        self.assertEqual(states("funcional", GOOD + IRQ, debug=True)["sem-oops"], "PASS")
        self.assertEqual(states("funcional", GOOD + IRQ + "BUG: x\n", debug=True)["sem-oops"], "FAIL")

    def test_parametro_sem_consumidor_reprova(self):
        log = GOOD.replace("androidboot.hardware=r8q", "androidboot.hardware=r8q binder.impl=rust")
        self.assertEqual(states("funcional", log)["cmdline-parametros"], "FAIL")

    def test_queda_exige_panic_e_reinicio(self):
        self.assertEqual(states("queda", PHONE, timed_out=True)["queda"], "FAIL")
        self.assertEqual(states("queda", PHONE.replace("Rebooting", ""))["queda"], "FAIL")
        self.assertEqual(states("queda", "TEST queda FAIL continuou\n" + PHONE)["queda"], "FAIL")

    def test_log_ou_pedido_que_some_no_reinicio_reprova(self):
        for name in run_vm.SAVED + run_vm.RESTART:
            with self.subTest(name):
                self.assertEqual(states("queda", PHONE.replace(f"TEST {name} PASS ok\n", ""))[name], "FAIL")
                self.assertEqual(states("queda", PHONE.replace(f"{name} PASS", f"{name} FAIL"))[name], "FAIL")

    def test_log_no_mapa_da_samsung(self):
        def memory(at, start, size, text, sig=run_vm.RAM_SIG):
            raw = bytearray(1 << 20)
            raw[at : at + 12] = struct.pack("<3I", sig, start, size)
            raw[at + 12 : at + 12 + len(text)] = text
            return bytes(raw)

        console, dump = run_vm.STOCK_CONSOLE, run_vm.STOCK_DUMP
        self.assertEqual(run_vm.stock_zone(memory(console, 5, 5, b"panic"), console), b"panic")
        self.assertEqual(run_vm.stock_zone(memory(console, 2, 5, b"icpan"), console), b"panic", "o anel já deu a volta")
        for bad in (memory(0x60000, 5, 5, b"panic"), memory(console, 5, 0x40000, b"panic"), memory(console, 6, 5, b"panic"), memory(console, 5, 5, b"panic", 1)):
            self.assertEqual(run_vm.stock_zone(bad, console), b"")
        squeeze = zlib.compressobj(9, zlib.DEFLATED, -15)
        packed = b"====1767139200.000001-C\n" + squeeze.compress(b"kernel BUG at" * 900) + squeeze.flush()
        self.assertEqual(run_vm.stock_zone(memory(dump, len(packed), len(packed), packed), dump), b"kernel BUG at" * 900)
        self.assertEqual(run_vm.stock_zone(memory(dump, 40, 40, packed[:24] + b"\xff" * 16), dump), b"")

    def test_semente_zerada_contada_como_entropia_reprova(self):
        self.assertEqual(states("queda", PHONE.replace("ignoring all-zero rng-seed", ""))["semente-zerada"], "FAIL")
        self.assertEqual(states("queda", PHONE.replace("disabled due to lack of seed", "enabled"))["kaslr-sem-semente"], "FAIL")


if __name__ == "__main__":
    unittest.main()
