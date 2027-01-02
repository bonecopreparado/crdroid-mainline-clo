# SPDX-License-Identifier: Apache-2.0
"""tools/why_recovery.sh em uma raiz falsa: acha os pedidos, esconde o que é do aparelho e não grava nada."""
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "tools/why_recovery.sh"
SERIAL, IMEI = "RFTESTE1234", "123456789012345"


class WhyRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.put("proc/cmdline", f"a androidboot.serialno={SERIAL} androidboot.ap_serial=0x7FAAAAAA androidboot.revision=8\n")
        self.put("sys/kernel/debug/regmap/0-00.1.auto/registers", "00: 01\n8f: 02\nc0: 80\nf0: 11\n")
        self.put("dev/block/by-name/misc", "boot-recovery" + "\0" * 4000)
        self.put("dev/block/by-name/param", "\0" * 100 + "x\0reboot_recovery_cause\0")
        self.put("dev/block/by-name/efs", "reboot segredo")
        self.put("dev/block/by-name/boot", "ANDROID!" + "\0" * 5000)
        self.put("tmp/recovery.log", f"oi {SERIAL}\n")
        self.put("sys/fs/pstore/console-ramoops-0", f"queda {SERIAL} {IMEI}\n")

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def state(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}

    def test_le_e_esconde(self):
        before = self.state()
        out = subprocess.run(["sh", SCRIPT], env={**os.environ, "R": str(self.root)}, capture_output=True, text=True, check=True).stdout
        for part in ("8f: 02 c0: 80", "boot-recovery", "reboot_recovery_cause", "queda <SERIAL> <NUM>", "== fim"):
            self.assertIn(part, out)
        for part in (SERIAL, IMEI, "7FAAAAAA", "segredo", "f0: 11"):
            self.assertNotIn(part, out)
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
