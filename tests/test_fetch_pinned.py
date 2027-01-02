# SPDX-License-Identifier: Apache-2.0
"""tools/fetch_pinned.py com um servidor local em que o commit fixado saiu da branch."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fetch_pinned  # noqa: E402


class FetchPinned(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.server, self.ws = self.top / "servidor/a", self.top / "ws"
        self.server.mkdir(parents=True)
        self.git(self.server, "init", "-q")
        self.git(self.server, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.git(self.server, "commit", "-q", "--allow-empty", "-m", "fixado")
        self.old = self.git(self.server, "rev-parse", "HEAD")
        self.git(self.server, "commit", "-q", "--allow-empty", "--amend", "-m", "reescrito")
        self.repo = self.ws / ".repo/projects/x/a.git"
        self.git(self.top, "clone", "-q", "--bare", "--single-branch", f"file://{self.server}", str(self.repo))

    def git(self, where, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", **{f"GIT_{w}_{k}": "t@example.com" for w in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}
        return subprocess.run(["git", *args], cwd=where, env=env, check=True, capture_output=True, text=True).stdout.strip()

    def run_it(self, sha):
        lock = self.top / "lock.xml"
        lock.write_text(f'<manifest><remote name="r" fetch="file://{self.top}/servidor"/><default remote="r"/>'
                        f'<project name="a" path="x/a" revision="{sha}"/><project name="b" revision="refs/tags/v1"/></manifest>')  # fmt: skip
        r = subprocess.run([sys.executable, "-B", ROOT / "tools/fetch_pinned.py", self.ws, "--lock", lock], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_busca_o_commit_que_saiu_da_branch(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.repo, "cat-file", "-e", self.old + "^{commit}")
        self.assertEqual(self.run_it(self.old), (0, "OK x/a\n1 buscados, 0 com problema\n"))
        self.git(self.repo, "cat-file", "-e", self.old + "^{commit}")
        self.assertIn("0 buscados", self.run_it(self.old)[1])

    def test_falha_e_ausente(self):
        code, out = self.run_it("a" * 40)
        self.assertEqual(code, 1)
        self.assertIn("FALHOU x/a", out)
        self.repo.rename(self.repo.with_name("outro.git"))
        self.assertIn("AUSENTE x/a", self.run_it(self.old)[1])

    def test_o_manifesto_de_verdade_vira_endereco(self):
        rows = list(fetch_pinned.projects(sorted((ROOT / "manifests/lock").glob("*.xml"))[-1]))
        self.assertGreater(len(rows), 300)
        for _, url, _ in rows:
            self.assertRegex(url, r"^https://[\w.-]+/[^ ]+$")
            self.assertNotIn("..", url)


if __name__ == "__main__":
    unittest.main()
