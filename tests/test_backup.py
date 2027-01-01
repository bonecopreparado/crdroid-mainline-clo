# SPDX-License-Identifier: Apache-2.0
"""tools/backup.py contra um adb falso, com partições que são arquivos comuns."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import backup  # noqa: E402
import collect_logs  # noqa: E402
import fixtures as fx  # noqa: E402

FAKE = '''#!%s
import hashlib, os, pathlib, sys
args = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write(repr(args) + "\\n")
if args == ["devices"]:
    print("List of devices attached\\nR5CN90ABCDE\\t" + os.environ.get("FAKE_STATE", "recovery"))
    sys.exit()
assert args[:2] == ["-s", "R5CN90ABCDE"], args
kind, command = args[2:]
disk = pathlib.Path(os.environ["FAKE_DISK"])
props = {"ro.product.device": os.environ.get("FAKE_DEVICE", "r8q"), "ro.boot.em.model": "SM-G781B", "ro.boot.bootloader": "G781BXXSGHYC4", "ro.boot.revision": "8"}
part = disk / command.rsplit("/", 1)[-1] if "/by-name/" in command else None
if command.startswith("getprop "):
    print(props.get(command.split()[1], ""))
elif command == "cat " + %r:
    print("SDC_805080") if "FAKE_PORT" not in os.environ else sys.exit(1)
elif command == "ls /dev/block/by-name/":
    print("\\n".join(sorted(p.name for p in disk.iterdir())))
elif command.startswith("blockdev --getsize64 "):
    print(part.stat().st_size)
elif command.startswith("sha256sum "):
    print(hashlib.sha256(part.read_bytes()).hexdigest() + "  " + str(part))
elif kind == "exec-out" and command.startswith("cat "):
    data = part.read_bytes()
    if part.name == os.environ.get("FAKE_CUT"):
        data = data[:-1]
    sys.stdout.buffer.write(data)
    if part.name == os.environ.get("FAKE_CHANGE"):
        part.write_bytes(b"x" * len(data))
else:
    sys.exit("comando inesperado: " + command)
''' % (sys.executable, backup.PANEL)


class Backup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-backup-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.adb, self.log, self.disk, self.out = (self.top / n for n in ("adb", "chamadas.txt", "disco", "copia"))
        self.adb.write_text(FAKE)
        self.adb.chmod(self.adb.stat().st_mode | stat.S_IXUSR)
        self.disk.mkdir()
        for i, name in enumerate((*backup.REQUIRED, "vbmeta", "modem", "cache", "super", "userdata")):
            (self.disk / name).write_bytes(name.encode() * (1000 + i))
        self.stock = fx.dtbo(*({**fx.overlay_tree(), "qcom,board-id": fx.cells(8, n)} for n in range(3)), size=8192)
        (self.disk / "dtbo").write_bytes(self.stock)
        (self.disk / "recovery").write_bytes(fx.boot(overlay=self.stock))
        self.sources = self.top / "fontes.json"
        self.sources.write_text(json.dumps({"partitions": dict.fromkeys(("boot", "recovery", "cache", "super"), 4000)}))

    def run_tool(self, *args, out=None, **env):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/backup.py"), "--adb", str(self.adb), "--out", str(out or self.out), "--yes", "--sources", str(self.sources), *args],
                           env={**os.environ, "FAKE_LOG": str(self.log), "FAKE_DISK": str(self.disk), **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def test_copia_conferida_e_privada(self):
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        copied = {p.stem for p in self.out.glob("*.img")}
        self.assertEqual(copied, {*backup.REQUIRED, "vbmeta", "modem"})
        for name in copied:
            self.assertEqual((self.out / f"{name}.img").read_bytes(), (self.disk / name).read_bytes())
        self.assertEqual(subprocess.run(["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=self.out).returncode, 0)
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o700)
        self.assertEqual({stat.S_IMODE(p.stat().st_mode) for p in self.out.iterdir()}, {0o600})
        self.assertIn("ro.boot.bootloader=G781BXXSGHYC4\n", (self.out / "identidade.txt").read_text())
        self.assertIn("painel=SDC_805080\n", (self.out / "identidade.txt").read_text())
        self.assertIn("userdata ", (self.out / "tamanhos.txt").read_text())
        self.assertNotIn("AVISO", out)
        self.assertNotIn("R5CN90ABCDE", out + "".join(p.read_text() for p in self.out.glob("*.txt")))

    def test_copia_extra(self):
        self.assertEqual(self.run_tool("--add", "super")[0], 0)
        self.assertTrue((self.out / "super.img").exists())

    def test_particao_menor_que_a_do_port(self):
        (self.disk / "super").write_bytes(b"s" * 3999)
        (self.disk / "cache").unlink()
        code, out = self.run_tool(FAKE_PORT="1")
        self.assertEqual(code, 0, out)
        self.assertIn("AVISO super tem 3999 bytes, e o port conta com 4000. Não instale.", out)
        self.assertIn("AVISO cache tem 0 bytes", out)
        self.assertIn("painel=não lido\n", (self.out / "identidade.txt").read_text())

    def test_copia_que_nao_serve_para_voltar(self):
        port = fx.dtbo(fx.overlay_tree(), size=8192)
        for name, data, text in (("dtbo", port, "dtbo.img não é o da Samsung"), ("dtbo", bytes(8192), "dtbo.img não é o da Samsung"),
                                 ("recovery", fx.boot(), "não leva o próprio overlay"), ("recovery", b"x" * 9000, "não leva o próprio overlay")):  # fmt: skip
            with self.subTest(text, size=len(data)):
                before = (self.disk / name).read_bytes()
                (self.disk / name).write_bytes(data)
                code, out = self.run_tool(out=self.top / f"{name}-{hash(data) & 0xFFFF:x}")
                (self.disk / name).write_bytes(before)
                self.assertEqual(code, 0, out)
                self.assertRegex(out, f"AVISO .*{text}")
                self.assertEqual(out.count("AVISO"), 1)

    def test_copia_que_nao_confere(self):
        for env in ({"FAKE_CUT": "efs"}, {"FAKE_CHANGE": "efs"}):
            with self.subTest(env):
                out_dir = self.top / next(iter(env))
                code, out = self.run_tool(out=out_dir, **env)
                self.assertEqual(code, 1, out)
                self.assertRegex(out, "FALHA efs: .*diferente")
                self.assertNotIn("efs.img", (out_dir / "SHA256SUMS").read_text().replace("sec_efs.img", ""))

    def test_recusa_antes_de_copiar(self):
        cases = [({"FAKE_STATE": "device"}, (), "Reinicie no recovery"), ({"FAKE_DEVICE": "r8s"}, (), "Exynos"), ({"FAKE_DEVICE": "x1q"}, (), "não como r8q"),
                 ({}, ("--add", "inexistente"), "não tem inexistente"), ({}, ("--add", "a;reboot"), "nome de partição inválido")]  # fmt: skip
        for env, args, text in cases:
            with self.subTest(text):
                code, out = self.run_tool(*args, **env)
                self.assertNotEqual(code, 0)
                self.assertIn(text, out)
                self.assertFalse(self.out.exists())
        (self.disk / "sec_efs").unlink()
        self.assertIn("não tem sec_efs", self.run_tool()[1])
        self.assertFalse(self.out.exists())

    def test_pasta_perigosa(self):
        (self.top / "repo/.git").mkdir(parents=True)
        self.assertIn("repositório Git", self.run_tool(out=self.top / "repo/sub/copia")[1])
        self.out.mkdir()
        self.assertIn("já existe", self.run_tool()[1])
        self.assertFalse(self.log.exists(), "não devia nem falar com o aparelho")

    def test_nenhum_comando_escreve(self):
        self.assertEqual(self.run_tool("--add", "super")[0], 0)
        for line in self.log.read_text().splitlines():
            self.assertIsNone(collect_logs.WRITES.search(line), line)
            self.assertNotIn("userdata'", line.replace("getsize64 /dev/block/by-name/userdata'", ""))


if __name__ == "__main__":
    unittest.main()
