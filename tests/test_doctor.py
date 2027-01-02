# SPDX-License-Identifier: Apache-2.0
"""tools/doctor.sh em uma máquina de mentira: o que falta, o pacote certo e os três motivos da rede."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "bash sh sed awk grep find sort tail head wc cat df nproc uname dirname realpath git python3 ls env".split()
KERNEL = "make flex bison bc perl cpio clang ld.lld llvm-nm bindgen".split()
OS = {"ubuntu": 'ID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 24.04"\n', "fedora": 'ID=fedora\nPRETTY_NAME="Fedora 43"\n',
      "arch": 'ID=arch\nPRETTY_NAME="Arch Linux"\n', "outra": "ID=slackware\n"}  # fmt: skip


class Doctor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-doctor-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.kit, self.bin = self.top / "kit", self.top / "bin"
        for d in (self.kit / "tools", self.kit / "manifests/lock", self.bin):
            d.mkdir(parents=True)
        shutil.copy(ROOT / "tools/doctor.sh", self.kit / "tools")
        (self.kit / "manifests/lock/recorte.xml").write_text("<manifest/>")
        (self.kit / "tools/patches.py").write_text("print('OK    69 patches em 12 projetos')\n")
        self.remotes(0, "8 ok")
        for name in BASE:
            (self.bin / name).symlink_to(shutil.which(name))
        for name in KERNEL:
            self.program(name, f'echo "{name} 1.0"')
        sysroot = self.top / "rust"
        (sysroot / "lib/rustlib/src/rust/library/core/src").mkdir(parents=True)
        self.library = sysroot / "lib/rustlib/src/rust/library/core/src/lib.rs"
        self.library.write_text("")
        self.program("rustc", f'[ "$1" = --print ] && echo {sysroot} || echo "rustc 1.93.1"')
        self.program("cc", f'read -r line; for h in $(cat {self.top}/sem 2>/dev/null); do case $line in *"$h"*) exit 1 ;; esac; done; exit 0')
        self.program("df", "echo cabeçalho; echo disco 0 0 900000000")

    def program(self, name, body):
        (self.bin / name).unlink(missing_ok=True)
        (self.bin / name).write_text(f"#!/bin/bash\n{body}\n")
        (self.bin / name).chmod(0o755)

    def remotes(self, code, text):
        (self.kit / "tools/check_remotes.py").write_text(f"import sys\nprint({text!r}, *sys.argv[1:])\nsys.exit({code})\n")

    def run_it(self, *args, system="ubuntu", **env):
        (self.top / "os").write_text(OS[system])
        r = subprocess.run([str(self.kit / "tools/doctor.sh"), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           env={"PATH": str(self.bin), "HOME": str(self.top), "R8Q_OS_RELEASE": str(self.top / "os"), "LC_ALL": "C.UTF-8", **env})  # fmt: skip
        return r.returncode, r.stdout

    def test_tudo_pronto_e_nada_muda(self):
        before = {p: p.stat().st_mtime_ns for p in self.top.rglob("*") if p.name != "os"}
        code, out = self.run_it("kernel")
        self.assertEqual(code, 0, out)
        self.assertIn("Pronto.", out)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.top.rglob("*") if p.name != "os"}, before)

    def test_pacote_certo_em_cada_distribuicao(self):
        (self.bin / "flex").unlink()
        (self.top / "sem").write_text("gelf.h libdw.h")
        for system, command in (("ubuntu", "sudo apt-get install --no-install-recommends flex libdw-dev libelf-dev"),
                                ("fedora", "sudo dnf install elfutils-devel elfutils-libelf-devel flex"), ("arch", "sudo pacman -S --needed flex libelf")):  # fmt: skip
            with self.subTest(system):
                code, out = self.run_it("kernel", system=system)
                self.assertEqual(code, 1)
                self.assertIn("FALTA  flex: Kconfig e dtc", out)
                self.assertIn("FALTA  cabeçalho gelf.h: módulos", out)
                self.assertIn(command, out)
        code, out = self.run_it("kernel", system="outra")
        self.assertEqual(code, 1)
        self.assertNotIn("sudo", out)

    def test_cada_trilha_pede_o_seu(self):
        self.assertNotIn("repo:", self.run_it("kernel")[1])
        out = self.run_it("rom", R8Q_MIN_RAM_GB="1")[1]
        self.assertIn("FALTA  repo: baixar o Android", out)
        self.assertNotIn("qemu", out)
        self.assertIn("FALTA  qemu-system-aarch64", self.run_it("vm")[1])
        self.assertIn("RAM para a ROM: há", self.run_it("rom", R8Q_MIN_RAM_GB="99999")[1])
        self.program("df", "echo cabeçalho; echo disco 0 0 90000000")
        self.assertIn("disco para a ROM", self.run_it("rom", R8Q_MIN_RAM_GB="1")[1])

    def test_rust_sem_fontes(self):
        """O Kconfig só apaga o CONFIG_RUST e o Binder junto. Aqui isso vira falta."""
        self.library.unlink()
        code, out = self.run_it("kernel")
        self.assertEqual(code, 1)
        self.assertIn("rustup component add rust-src", out)

    def test_os_tres_motivos_da_rede(self):
        for code, text, want, rc in ((1, "SUMIU device", "algum commit sumiu", 1), (4, "SEM ACESSO device", "falta credencial", 1),
                                     (3, "SEM RESPOSTA device", "Só a rede falhou", 3), (2, "erro", "o verificador parou", 1)):  # fmt: skip
            with self.subTest(text):
                self.remotes(code, text)
                got, out = self.run_it("kernel")
                self.assertEqual(got, rc, out)
                self.assertIn(want, out)
        self.assertEqual(self.run_it("kernel", R8Q_OFFLINE="1")[0], 0)

    def test_workspace(self):
        ws = self.top / "ws"
        self.assertIn("vazio. Comece", self.run_it(ws, "kernel")[1])
        self.assertFalse(ws.exists())
        ws.mkdir()
        (ws / "foto.jpg").write_text("x")
        self.assertIn("a pasta tem outros arquivos", self.run_it(ws, "kernel")[1])
        (ws / ".r8q-so-kernel").write_text("")
        out = self.run_it(ws, "kernel")[1]
        self.assertIn("só o kernel. Não serve para a ROM", out)
        self.assertIn("FALTA  kernel/mainline/sm8250 não foi baixado", out)
        repo, env = ws / "kernel/configs", {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
        repo.mkdir(parents=True)
        for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "t"]):
            subprocess.run(["git", *args], cwd=repo, check=True, env=env)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
        (self.kit / "manifests/lock/recorte.xml").write_text(f'<manifest><project path="kernel/configs" revision="{head}"/></manifest>')
        self.assertIn("kernel/configs parte do commit do manifesto, com 0 patch(es)", self.run_it(ws, "kernel")[1])
        (self.kit / "manifests/lock/recorte.xml").write_text(f'<manifest><project path="kernel/configs" revision="{"a" * 40}"/></manifest>')
        self.assertIn("não parte de aaaaaaaaaaaa", self.run_it(ws, "kernel")[1])

    def test_argumento_estranho(self):
        code, out = self.run_it("flash")
        self.assertEqual(code, 2)
        self.assertIn("não conheço a trilha flash", out)


if __name__ == "__main__":
    unittest.main()
