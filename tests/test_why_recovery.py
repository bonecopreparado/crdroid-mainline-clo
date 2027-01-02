# SPDX-License-Identifier: Apache-2.0
"""tools/why_recovery.sh em uma raiz falsa: acha os pedidos, esconde o que é do aparelho e não grava nada."""
import hashlib
import os
import shutil
import struct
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
        self.put("proc/cmdline", f"a androidboot.serialno={SERIAL} androidboot.ap_serial=0x7FAAAAAA androidboot.revision=8 sec_log=0x1000@0x9F200000\n")
        self.put("sys/kernel/debug/regmap/0-00.1.auto/registers", "00: 01\n8f: 02\nc0: 80\nf0: 11\n")
        self.put("dev/block/by-name/misc", "boot-recovery" + "\0" * 4000)
        self.put("dev/block/by-name/param", "\0" * 100 + "x\0reboot_recovery_cause\0")
        self.put("dev/block/by-name/efs", "reboot segredo")
        self.put("dev/block/by-name/boot", "ANDROID!" + "\0" * 5000)
        self.put("tmp/recovery.log", f"oi {SERIAL}\n")
        self.put("sys/fs/pstore/console-ramoops-0", f"queda {SERIAL} {IMEI}\n")

        # Um devmem de mentira, que lê de um arquivo o que estaria no endereço
        log = b"Booting recovery: motivo de teste " + SERIAL.encode() + b"\n" + b"." * 5
        (self.root / "mem").write_bytes(struct.pack("<4I", 1, 0x4D474F4C, len(log), 0) + log.ljust(4080, b"\0"))
        self.put("dev/mem", "")
        self.put("bin/devmem", f"""#!/usr/bin/env python3
import sys
at, size = int(sys.argv[1], 16) - 0x9F200000, int(sys.argv[2])
assert len(sys.argv) == 3 and 0 <= at < 4096, "fora do log ou gravação"
print(f"0x{{int.from_bytes(open({str(self.root / 'mem')!r}, 'rb').read()[at:at + size], 'little'):0{{size * 2}}x}}")
""")
        self.put("bin/dmesg", "#!/bin/sh\necho kernel de teste\n")
        if not shutil.which("xxd"):  # o toybox do recovery tem; a máquina do teste pode não ter
            self.put("bin/xxd", """#!/usr/bin/env python3
import sys
data = sys.stdin.buffer.read()
if "-r" in sys.argv:
    sys.stdout.buffer.write(bytes.fromhex(data.decode()))
else:
    for i in range(0, len(data), 16):
        print(f"{i:08x}: {data[i:i + 16].hex(' ')}  {''.join(chr(c) if 32 <= c < 127 else '.' for c in data[i:i + 16])}")
""")
        for tool in (self.root / "bin").iterdir():
            tool.chmod(0o755)

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def state(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}

    def test_le_e_esconde(self):
        before = self.state()
        out = subprocess.run(["sh", SCRIPT], env={**os.environ, "R": str(self.root), "PATH": f"{self.root}/bin:{os.environ['PATH']}"}, capture_output=True, text=True, check=True).stdout
        for part in ("8f: 02 c0: 80", "boot-recovery", "reboot_recovery_cause", "queda <SERIAL> <NUM>", "Booting recovery: motivo de teste <SERIAL>", "== fim"):
            self.assertIn(part, out)
        for part in (SERIAL, IMEI, "7FAAAAAA", "segredo", "f0: 11"):
            self.assertNotIn(part, out)
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
