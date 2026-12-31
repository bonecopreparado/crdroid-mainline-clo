# SPDX-License-Identifier: Apache-2.0
"""tools/patches.py contra repositórios Git descartáveis."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = {
    **os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "LC_ALL": "C",
    "GIT_AUTHOR_NAME": "Autora", "GIT_AUTHOR_EMAIL": "autora@example.com", "GIT_AUTHOR_DATE": "2026-12-01T00:00:00Z",
    "GIT_COMMITTER_NAME": "Teste", "GIT_COMMITTER_EMAIL": "teste@example.com", "GIT_COMMITTER_DATE": "2026-12-01T00:00:00Z",
}  # fmt: skip


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode().strip()


def commit(tree, name, text, message):
    (tree / name).write_text(text)
    git(tree, "add", name)
    git(tree, "commit", "-q", "-m", message)
    return git(tree, "rev-parse", "HEAD")


class Patches(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-patches-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.ws, self.series = self.top / "ws", self.top / "patches" / "series.json"
        self.data = {"schema": 1, "groups": {"base": "sempre", "extra": "opcional"}, "projects": []}
        self.tips = {p: self.project(p) for p in ("a/um", "b/dois")}
        self.save()

    def project(self, path):
        """Cria o projeto na base e deixa dois patches exportados, o segundo num grupo opcional."""
        tree, out = self.ws / path, self.series.parent / path
        tree.mkdir(parents=True)
        git(tree, "init", "-q", "-b", "main")
        base = commit(tree, "f.txt", "1\n2\n3\n4\n5\n6\n7\n8\n", "base")
        git(tree, "checkout", "-q", "-b", "trabalho")
        commit(tree, "f.txt", "um\n2\n3\n4\n5\n6\n7\n8\n", "Muda a primeira linha")
        first = git(tree, "rev-parse", "HEAD")
        tip = commit(tree, "f.txt", "um\n2\n3\n4\n5\n6\n7\noito\n", "Muda a última linha")
        git(tree, "format-patch", "-q", "--no-signature", "-o", str(out), f"{base}..{tip}")
        git(tree, "checkout", "-q", "--detach", base)
        git(tree, "branch", "-q", "-D", "trabalho")
        patches = []
        for file, group in zip(sorted(out.glob("*.patch")), ("base", "extra")):
            patches.append({
                "file": file.name, "group": group, "decision": "necessário" if group == "base" else "opcional",
                "why": "x", "test": "x", "revert": "x", "origin": {"kind": "próprio", "commits": []},
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            })  # fmt: skip
        self.data["projects"].append({"path": path, "base": base, "patches": patches})
        return {"base": base, "first": first, "tip": tip}

    def save(self):
        self.series.write_text(json.dumps(self.data))

    def run_tool(self, *args, env=ENV):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "patches.py"), "--series", str(self.series), *args],
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def head(self, path):
        return git(self.ws / path, "rev-parse", "HEAD")

    def tree(self, path, rev="HEAD"):
        return git(self.ws / path, "rev-parse", f"{rev}^{{tree}}")

    def ws_args(self, cmd, *extra):
        return self.run_tool(cmd, "--workspace", str(self.ws), *extra)

    def test_mesmo_commit_em_qualquer_maquina(self):
        """Inclusive onde o Git não tem identidade, caso em que o git am se recusa a rodar."""
        heads = set()
        nobody = {k: v for k, v in ENV.items() if not k.startswith(("GIT_COMMITTER_", "GIT_AUTHOR_"))} | {"HOME": str(self.top)}
        for env in (ENV, nobody, {**ENV, "GIT_COMMITTER_NAME": "Outra"}):
            code, out = self.run_tool("apply", "--workspace", str(self.ws), "--project", "a/um", env=env)
            self.assertEqual(code, 0, out)
            heads.add(self.head("a/um"))
            self.assertEqual(self.ws_args("revert", "--project", "a/um")[0], 0)
        self.assertEqual(len(heads), 1)
        self.assertEqual(git(self.ws / "a/um", "log", "-1", "--format=%an", "r8q-crdroid@{1}"), "Autora")

    def test_check_aceita_a_serie(self):
        self.assertEqual(self.run_tool("check")[0], 0)

    def test_check_recusa_erros(self):
        def broken(change, text):
            with self.subTest(text):
                saved = json.dumps(self.data)
                change(self.data["projects"][0])
                self.save()
                code, out = self.run_tool("check")
                self.assertEqual(code, 2, out)
                self.assertIn(text, out)
                self.data = json.loads(saved)
                self.save()

        broken(lambda p: p.update(base="main"), "base não é um SHA completo")
        broken(lambda p: p.update(path="../fora"), "caminho inválido")
        broken(lambda p: p["patches"].reverse(), "fora de ordem")
        broken(lambda p: p["patches"][0].update(sha256="0" * 64), "sha256 diferente")
        broken(lambda p: p["patches"][0].update(decision="opcional"), "sem explicação")
        broken(lambda p: p["patches"][0].update(why=""), "falta why")
        broken(lambda p: p["patches"][0].update(origin={"kind": "cherry-pick", "commits": ["abc"]}), "origem sem SHA completo")
        broken(lambda p: p["patches"].pop(), "não está em series.json")
        broken(lambda p: p["patches"][1].update(needs=["b/dois"]), "b/dois precisa vir antes")

    def test_check_recusa_caminho_fora_do_projeto(self):
        entry = self.data["projects"][0]["patches"][0]
        file = self.series.parent / "a/um" / entry["file"]
        file.write_bytes(file.read_bytes().replace(b"+++ b/f.txt", b"+++ b/../../fora.txt"))
        entry["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
        self.save()
        self.assertIn("caminho suspeito", self.run_tool("check")[1])

    def test_aplica_reconhece_e_desfaz(self):
        code, out = self.ws_args("apply")
        self.assertEqual(code, 0, out)
        for path, tips in self.tips.items():
            self.assertEqual(self.tree(path), self.tree(path, tips["first"]))
            self.assertEqual(git(self.ws / path, "log", "-1", "--format=%an"), "Autora")
            self.assertEqual(git(self.ws / path, "branch", "--show-current"), "r8q-crdroid")
        self.assertIn("já aplicado", self.ws_args("apply")[1])
        code, out = self.ws_args("apply", "--group", "extra")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.tree("a/um"), self.tree("a/um", self.tips["a/um"]["tip"]))
        self.assertIn("OK    a/um: base 1/1, extra 1/1\n", self.ws_args("status")[1])
        self.assertIn("já aplicado (2)", self.ws_args("apply")[1])
        code, out = self.ws_args("revert")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.head("a/um"), self.tips["a/um"]["base"])

    def test_resultado_nao_depende_da_maquina(self):
        self.ws_args("apply")
        before = self.head("a/um")
        self.ws_args("revert")
        self.ws_args("apply")
        self.assertEqual(self.head("a/um"), before)

    def test_recusa_arvore_suja(self):
        (self.ws / "a/um/f.txt").write_text("trabalho de alguém\n")
        code, out = self.ws_args("apply")
        self.assertEqual(code, 1)
        self.assertIn("FALHA a/um: há alterações locais", out)
        self.assertIn("OK    b/dois", out)
        self.assertEqual((self.ws / "a/um/f.txt").read_text(), "trabalho de alguém\n")

    def test_recusa_base_errada(self):
        tree = self.ws / "a/um"
        git(tree, "checkout", "-q", "--orphan", "outra")
        commit(tree, "f.txt", "nada\n", "outra história")
        code, out = self.ws_args("apply")
        self.assertEqual(code, 1)
        self.assertIn("não descende da base", out)

    def test_recusa_base_que_avancou(self):
        tip = commit(self.ws / "a/um", "g.txt", "x\n", "commit de fora")
        code, out = self.ws_args("apply")
        self.assertEqual(code, 1)
        self.assertIn("a base avançou", out)
        self.assertEqual(self.head("a/um"), tip)
        self.assertIn("não vou removê-los", self.ws_args("revert")[1])
        self.assertEqual(self.head("a/um"), tip)

    def test_conflito_nao_deixa_resto(self):
        path = self.series.parent / "a/um"
        entry = self.data["projects"][0]["patches"][1]
        entry.update(group="base", decision="necessário")
        file = path / entry["file"]
        file.write_bytes(file.read_bytes().replace(b"-8\n", b"-9\n"))
        entry["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
        self.save()
        code, out = self.ws_args("apply")
        self.assertEqual(code, 1)
        self.assertIn("conflito em 0002-", out)
        self.assertEqual(self.head("a/um"), self.tips["a/um"]["base"])
        self.assertEqual(git(self.ws / "a/um", "status", "--porcelain"), "")
        self.assertFalse((self.ws / "a/um/.git/rebase-apply").exists())
        self.assertIn("OK    b/dois: aplicados 1", out)

    def test_dependencia_entre_projetos(self):
        self.data["projects"][1]["patches"][1]["needs"] = ["a/um"]
        self.save()
        (self.ws / "a/um/f.txt").write_text("trabalho de alguém\n")
        code, out = self.ws_args("apply", "--group", "extra")
        self.assertEqual(code, 1)
        self.assertIn("FALHA b/dois: 0002-Muda-a-ltima-linha.patch depende de a/um, que está sem o grupo extra", out)
        self.assertEqual(self.head("b/dois"), self.tips["b/dois"]["base"])
        git(self.ws / "a/um", "checkout", "f.txt")
        self.assertEqual(self.ws_args("apply", "--group", "extra")[0], 0)
        code, out = self.ws_args("revert", "--project", "a/um")
        self.assertEqual(code, 1)
        self.assertIn("desfaça antes b/dois (extra)", out)
        self.assertEqual(self.ws_args("revert")[0], 0)
        self.assertEqual(self.head("a/um"), self.tips["a/um"]["base"])

    def test_nao_toma_a_branch_de_outro(self):
        tree = self.ws / "a/um"
        git(tree, "checkout", "-q", "-b", "r8q-crdroid")
        tip = commit(tree, "g.txt", "x\n", "trabalho de alguém")
        git(tree, "checkout", "-q", "--detach", self.tips["a/um"]["base"])
        code, out = self.ws_args("apply")
        self.assertEqual(code, 1)
        self.assertIn("já existe uma branch r8q-crdroid", out)
        self.assertEqual(git(tree, "rev-parse", "r8q-crdroid"), tip)

    def test_projeto_ausente(self):
        (self.ws / "a").rename(self.ws / "z")
        code, out = self.ws_args("status")
        self.assertEqual(code, 1)
        self.assertIn("projeto ausente", out)


if __name__ == "__main__":
    unittest.main()
