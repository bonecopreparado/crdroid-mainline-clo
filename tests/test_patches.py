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
        self.data = {"schema": 2, "groups": {"base": {"about": "sempre"}, "extra": {"about": "opcional"}},
                     "profiles": {"reference": {"about": "controle", "groups": []}}, "projects": []}  # fmt: skip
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

    def several(self, lines, context=3):
        """Um projeto com um patch por linha do arquivo, cada um em um grupo. Devolve a base."""
        tree, out = self.ws / "c/tres", self.series.parent / "c/tres"
        tree.mkdir(parents=True)
        git(tree, "init", "-q", "-b", "main")
        text = [f"linha {n}\n" for n in range(40)]
        base = commit(tree, "g.txt", "".join(text), "base")
        git(tree, "checkout", "-q", "-b", "trabalho")
        patches = []
        for n, (group, line) in enumerate(lines, 1):
            text[line] = f"{group}\n"
            commit(tree, "g.txt", "".join(text), f"grupo {group}")
            git(tree, "format-patch", "-q", "--no-signature", f"-U{context}", "--start-number", str(n), "-1", "-o", str(out))
            file = next(out.glob(f"{n:04d}-*.patch"))
            patches.append({"file": file.name, "group": group, "decision": "necessário" if group == "base" else "opcional", "why": "x", "test": "x",
                            "revert": "x", "origin": {"kind": "próprio", "commits": []}, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})  # fmt: skip
            self.data["groups"].setdefault(group, {"about": group})
        git(tree, "checkout", "-q", "--detach", base)
        git(tree, "branch", "-q", "-D", "trabalho")
        self.data["projects"].append({"path": "c/tres", "base": base, "patches": patches})
        self.save()
        return base

    def lines(self):
        return [x for x in (self.ws / "c/tres/g.txt").read_text().split("\n") if x and not x.startswith("linha")]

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

    def test_serie_que_mudou(self):
        """Depois de um git pull a árvore tem os patches antigos. Eles saem, e o que é do usuário fica."""
        base = self.several([("base", 3), ("g1", 20)])
        self.data["profiles"]["p"] = {"about": "x", "groups": ["g1"]}
        self.save()
        self.assertEqual(self.ws_args("apply", "--project", "c/tres", "--profile", "p")[0], 0)
        patch = self.data["projects"][-1]["patches"][1]
        file = self.series.parent / "c/tres" / patch["file"]
        file.write_text(file.read_text().replace("+g1", "+g1 corrigido"))
        patch["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
        self.save()
        self.assertIn("1 patch(es) de outra versão", self.ws_args("status", "--project", "c/tres")[1])
        code, out = self.ws_args("apply", "--project", "c/tres", "--profile", "p")
        self.assertEqual((code, self.lines()), (1, ["base", "g1"]))
        self.assertIn("de outra versão desta série", out)
        code, out = self.ws_args("apply", "--project", "c/tres", "--profile", "p", "--switch")
        self.assertEqual((code, self.lines()), (0, ["base", "g1 corrigido"]), out)
        # Um commit do usuário por cima impede a volta, mesmo com patches antigos embaixo.
        file.write_text(file.read_text().replace("corrigido", "de novo"))
        patch["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
        self.save()
        tip = commit(self.ws / "c/tres", "meu.txt", "x\n", "trabalho meu")
        for args in (("apply", "--profile", "p", "--switch"), ("revert",)):
            self.assertEqual(self.ws_args(args[0], "--project", "c/tres", *args[1:])[0], 1)
            self.assertEqual(self.head("c/tres"), tip)
        git(self.ws / "c/tres", "reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(self.ws_args("revert", "--project", "c/tres")[0], 0)
        self.assertEqual(self.head("c/tres"), base)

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

    def test_grupos_com_dependencia_e_exclusao(self):
        base = self.several([("rapido", 0), ("lento", 10), ("turbo", 20)])
        groups = self.data["groups"]
        groups["turbo"]["requires"] = ["rapido"]
        groups["lento"].update(conflicts=["rapido"], why_not="os dois mexem no relógio")
        self.save()
        self.assertEqual(self.run_tool("check")[0], 0)
        self.assertEqual(self.run_tool("groups", "--group", "turbo")[1], "rapido turbo\n")
        # O exigido entra junto, na ordem da série.
        code, out = self.ws_args("apply", "--group", "turbo", "--project", "c/tres")
        self.assertEqual((code, self.lines()), (0, ["rapido", "turbo"]), out)
        self.assertIn("grupos: base rapido turbo", out)
        self.assertIn("já aplicado (2)", self.ws_args("apply", "--group", "turbo", "--project", "c/tres")[1])
        # Exclusão pedida de uma vez, e também contra o que já está na árvore, nos dois sentidos.
        for asked in (("lento", "turbo"), ("turbo", "lento")):
            code, out = self.ws_args("apply", *(x for g in asked for x in ("--group", g)))
            self.assertEqual(code, 2)
            self.assertIn("lento e rapido não podem ficar juntos: os dois mexem no relógio", out)
        code, out = self.ws_args("apply", "--group", "lento", "--project", "c/tres")
        self.assertEqual((code, self.lines()), (1, ["rapido", "turbo"]))
        self.assertIn("Rode revert e aplique só um", out)
        self.assertEqual(self.ws_args("revert", "--project", "c/tres")[0], 0)
        self.assertEqual(self.head("c/tres"), base)
        self.assertEqual(self.ws_args("apply", "--group", "lento", "--project", "c/tres")[0], 0)
        self.assertEqual(self.lines(), ["lento"])
        code, out = self.ws_args("apply", "--group", "rapido", "--project", "c/tres")
        self.assertEqual((code, self.lines()), (1, ["lento"]))
        self.assertEqual(self.ws_args("revert", "--project", "c/tres")[0], 0)
        self.assertEqual(self.head("c/tres"), base)

    def test_ordem_da_serie_nao_depende_do_pedido(self):
        self.several([("um", 0), ("dois", 10), ("tres", 20)])
        heads = set()
        for asked in (("um", "dois", "tres"), ("tres", "dois", "um")):
            self.assertEqual(self.ws_args("apply", "--project", "c/tres", *(x for g in asked for x in ("--group", g)))[0], 0)
            heads.add(self.head("c/tres"))
            self.ws_args("revert", "--project", "c/tres")
        self.assertEqual(len(heads), 1)
        self.assertEqual(self.ws_args("apply", "--project", "c/tres", "--group", "dois")[0], 0)
        code, out = self.ws_args("apply", "--project", "c/tres", "--group", "um")
        self.assertEqual(code, 1)
        self.assertIn("fora de ordem, use revert", out)
        self.assertEqual(self.lines(), ["dois"])

    def test_patch_com_menos_contexto(self):
        """Gravado com uma linha de contexto, para conviver com outro na mesma região: ainda é reconhecido."""
        self.several([("base", 3), ("g1", 20)], context=1)
        for _ in range(2):
            code, out = self.ws_args("apply", "--project", "c/tres", "--group", "g1")
            self.assertEqual((code, self.lines()), (0, ["base", "g1"]), out)
        self.assertIn("já aplicado (2)", out)
        code, out = self.ws_args("status", "--project", "c/tres")
        self.assertEqual(code, 0, out)
        # A mesma posição com outro texto continua sendo commit de fora.
        tree = self.ws / "c/tres"
        text = (tree / "g.txt").read_text().replace("g1\n", "outra coisa\n")
        commit(tree, "g.txt", text, "de fora")
        self.assertIn("não são da série", self.ws_args("apply", "--project", "c/tres", "--group", "g1")[1])

    def test_check_recusa_grupos_errados(self):
        self.several([("um", 0), ("dois", 10), ("tres", 20)])
        good = json.dumps(self.data)

        def broken(text, **changes):
            with self.subTest(text):
                self.data = json.loads(good)
                for name, value in changes.items():
                    self.data["groups"][name].update(value)
                self.save()
                code, out = self.run_tool("check")
                self.assertEqual(code, 2, out)
                self.assertIn(text, out)

        broken("ciclo entre grupos: um → dois → tres → um", um={"requires": ["dois"]}, dois={"requires": ["tres"]}, tres={"requires": ["um"]})
        broken("requires aponta para 'um'", um={"requires": ["um"]})
        broken("conflicts aponta para 'quatro'", um={"conflicts": ["quatro"]})
        broken("requires aponta para 'base'", um={"requires": ["base"]})
        broken("grupo um: dois e tres não podem", um={"requires": ["dois", "tres"]}, dois={"conflicts": ["tres"]})
        broken("sem about", um={"about": ""})
        self.data = json.loads(good)
        self.data["groups"]["vazio"] = {"about": "nada"}
        self.save()
        self.assertIn("grupo vazio: não tem nenhum patch", self.run_tool("check")[1])
        for profiles, text in (({}, "reference tem que existir"), ({"reference": {"about": "x", "groups": ["um"]}}, "não ter grupos"),
                               ({"reference": {"about": "x", "groups": []}, "novo": {"about": "x", "groups": ["nada"]}}, "perfil novo: grupo desconhecido")):  # fmt: skip
            self.data = {**json.loads(good), "profiles": profiles}
            self.save()
            self.assertIn(text, self.run_tool("check")[1])

    def test_perfis(self):
        self.several([("um", 0), ("dois", 10), ("tres", 20)])
        self.data["groups"]["dois"]["requires"] = ["um"]
        self.data["profiles"].update(cheio={"about": "x", "groups": ["um", "dois"]}, outro={"about": "x", "groups": ["tres"]},
                                     falta={"about": "x", "groups": ["dois"]})  # fmt: skip
        self.save()
        self.assertIn("perfil falta: escreva também o que ele exige: um", self.run_tool("check")[1])
        del self.data["profiles"]["falta"]
        self.save()
        self.assertEqual(self.ws_args("apply", "--profile", "cheio")[0], 0)
        self.assertEqual(self.lines(), ["um", "dois"])
        self.assertEqual(self.ws_args("apply", "--profile", "cheio")[0], 0)
        # Trocar de perfil sem revert deixaria os grupos do anterior, inclusive em projetos que o novo não usa.
        for profile in ("outro", "reference"):
            code, out = self.ws_args("apply", "--profile", profile)
            self.assertEqual((code, self.lines()), (1, ["um", "dois"]))
            self.assertIn("a árvore tem dois, um, que não é do perfil", out)
        code, out = self.ws_args("apply", "--profile", "reference", "--switch")
        self.assertEqual((code, self.lines()), (0, []), out)
        self.assertIn("para trocar de perfil", out)
        # Nada sobra, mas o grupo que falta vem antes do que já está lá.
        self.data["profiles"]["tudo"] = {"about": "x", "groups": ["um", "dois", "tres"]}
        self.save()
        self.assertEqual(self.ws_args("apply", "--profile", "outro")[0], 0)
        code, out = self.ws_args("apply", "--profile", "tudo")
        self.assertEqual((code, self.lines()), (1, ["tres"]))
        self.assertIn("fora de ordem", out)
        code, out = self.ws_args("apply", "--profile", "tudo", "--switch")
        self.assertEqual((code, self.lines()), (0, ["um", "dois", "tres"]), out)
        self.assertEqual(self.run_tool("groups", "--profile", "cheio", "--kernel")[1], "\n")
        self.data["groups"]["dois"]["kernel"] = True
        self.save()
        self.assertEqual(self.run_tool("groups", "--profile", "cheio", "--kernel")[1], "dois\n")
        self.assertEqual(self.ws_args("revert")[0], 0)
        self.assertEqual(self.ws_args("apply", "--profile", "outro")[0], 0)
        self.assertEqual(self.lines(), ["tres"])
        self.assertEqual(self.ws_args("apply", "--profile", "nenhum")[0], 2)

    def test_identidade(self):
        self.several([("um", 0), ("dois", 10)])
        self.data["profiles"]["cheio"] = {"about": "x", "groups": ["um"]}
        self.save()
        ident = lambda *a: self.run_tool("id", *a)[1].strip()  # noqa: E731
        first = ident("--profile", "reference")
        self.assertRegex(first, r"^[0-9a-f]{12}$")
        self.assertEqual(first, ident())
        self.assertEqual(ident("--profile", "cheio"), ident("--group", "um"))
        self.assertEqual(len({first, ident("--group", "um"), ident("--group", "dois"), ident("--group", "um", "--group", "dois")}), 4)
        extra = self.top / "manifesto.xml"
        extra.write_text("a")
        with_file = ident("--extra", str(extra))
        extra.write_text("b")
        self.assertEqual(len({first, with_file, ident("--extra", str(extra))}), 3)
        entry = self.data["projects"][-1]["patches"][1]
        file = self.series.parent / "c/tres" / entry["file"]
        file.write_bytes(file.read_bytes().replace(b"grupo dois", b"grupo  dois"))
        entry["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
        self.save()
        self.assertEqual(ident(), first)  # o patch mudado não faz parte deste conjunto

    def test_projeto_ausente(self):
        (self.ws / "a").rename(self.ws / "z")
        code, out = self.ws_args("status")
        self.assertEqual(code, 1)
        self.assertIn("projeto ausente", out)


if __name__ == "__main__":
    unittest.main()
