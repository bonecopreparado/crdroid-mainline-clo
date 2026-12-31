# SPDX-License-Identifier: Apache-2.0
"""tools/check_remotes.py contra repositórios Git locais no lugar dos servidores."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check_remotes  # noqa: E402

ID = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
ID |= {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in (("NAME", "t"), ("EMAIL", "t@example.com"))}


class Remotes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-remotes-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        for name in ("rom", "vendor", "a"):
            self.git(name, "init", "-q", "-b", "main")
            self.git(name, "commit", "-q", "--allow-empty", "-m", "um")
        self.pinned = {n: self.git(n, "rev-parse", "HEAD") for n in ("rom", "vendor", "a")}

    def git(self, name, *args):
        (self.top / name).mkdir(exist_ok=True)
        return subprocess.run(["git", *args], cwd=self.top / name, env={**os.environ, **ID}, check=True, capture_output=True, text=True).stdout.strip()

    def run_tool(self, add="a"):
        url = f"file://{self.top}"
        pin = lambda n: {"branch": "main", "revision": self.pinned[n]}  # noqa: E731
        sources = self.top / "sources.json"
        sources.write_text(json.dumps({
            "rom": {"manifest": {"url": f"{url}/rom", **pin("rom")}, "vendor": {"path": "v", "name": "vendor", **pin("vendor")}},
            "platform": [], "remotes": {"r": url},
            "additions": [{"path": "p/a", "name": add, "remote": "r", "upstream": "main", "revision": self.pinned["a"]}],
        }))  # fmt: skip
        out = io.StringIO()
        real = check_remotes.targets
        local = lambda s: ((p, u.replace("https://github.com", url), b, r) for p, u, b, r in real(s))  # noqa: E731
        with mock.patch.object(check_remotes, "targets", local), mock.patch.object(check_remotes.time, "sleep"), \
             mock.patch.object(sys, "argv", ["x", "--sources", str(sources)]), contextlib.redirect_stdout(out):  # fmt: skip
            return check_remotes.main(), out.getvalue()

    def test_pontas_iguais(self):
        self.assertEqual(self.run_tool(), (0, "3 ok, 0 avançou, 0 sumiu, 0 sem resposta\n"))

    def test_branch_que_avancou_so_avisa(self):
        self.git("a", "commit", "-q", "--allow-empty", "-m", "dois")
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertIn("AVANÇOU      p/a", out)

    def test_sha_perdido_reprova(self):
        self.git("a", "commit", "-q", "--amend", "--allow-empty", "-m", "outro")
        self.git("a", "reflog", "expire", "--expire=now", "--all")
        self.git("a", "gc", "-q", "--prune=now")
        code, out = self.run_tool()
        self.assertEqual(code, 1, out)
        self.assertIn("SUMIU        p/a", out)

    def test_servidor_fora_do_ar_e_inconclusivo(self):
        with mock.patch.object(check_remotes, "GONE", ()):
            code, out = self.run_tool(add="nao-existe")
        self.assertEqual(code, 3, out)
        self.assertIn("SEM RESPOSTA p/a", out)


if __name__ == "__main__":
    unittest.main()
