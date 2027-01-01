#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confere, aplica e desfaz as séries de patches de patches/series.json.

    tools/patches.py check
    tools/patches.py list
    tools/patches.py status --workspace ~/android/r8q-crdroid
    tools/patches.py apply  --workspace ~/android/r8q-crdroid [--profile performance] [--group udfps ...]
    tools/patches.py revert --workspace ~/android/r8q-crdroid
    tools/patches.py id --profile performance [--extra manifests/lock/....xml]

`check` não usa rede nem árvore Android. `apply` só trabalha em projeto limpo e
na base registrada, reconhece patches que já estão lá e, no primeiro conflito,
desfaz o que fez naquele projeto. Os outros projetos seguem, menos os que
dependem do que falhou (campo needs).

Um grupo pode exigir outros (requires), que entram junto, e excluir outros
(conflicts), que não podem estar na árvore. Um perfil é uma lista de grupos. Com
--profile, a árvore tem que ficar só com os grupos dele. Para trocar de perfil,
rode revert antes ou use --switch, que devolve à base só os projetos com sobra, que
têm de receber um patch no meio da série ou que têm patches de outra versão dela,
como depois de um git pull. Commit que não é desta ferramenta nunca é removido.

`id` imprime a identidade do conjunto: muda se mudar um grupo, a base de um
projeto ou o conteúdo de um patch.

Saída: 0 tudo certo, 1 algum projeto falhou, 2 uso ou arquivo inválido.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "r8q-crdroid"
KERNEL = "kernel/mainline/sm8250"
SHA = re.compile(r"[0-9a-f]{40}")
DECISIONS = {"necessário", "opcional"}
ORIGINS = {"próprio", "cherry-pick", "revert"}
# git am sem hooks nem assinatura e com committer fixo: o resultado não pode depender
# da máquina. O autor de cada patch continua o original.
GIT = ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0",
       "-c", "committer.name=r8q-crdroid", "-c", "committer.email=patches@r8q.invalid"]  # fmt: skip
OURS = "patches@r8q.invalid"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_COMMITTER_")}


class Error(Exception):
    pass


def git(cwd, *args, stdin=None, check=True):
    r = subprocess.run([*GIT, *args], cwd=cwd, env=ENV, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and r.returncode:
        raise Error(f"git {' '.join(args[:3])}: {r.stderr.decode(errors='replace').strip()[-400:]}")
    return r.stdout.decode(errors="replace").strip() if check else r


def patch_id(cwd, data):
    out = git(cwd, "patch-id", "--stable", stdin=data)
    return out.split()[0] if out else ""


def changes(data):
    """O que um diff muda, sem contexto nem posição. Um patch gravado com menos contexto do que o Git
    mostra, para conviver com outro na mesma região, tem outro patch-id depois de aplicado."""
    out, minus, plus = [], 0, 0
    for line in data.split(b"\n"):
        if minus or plus:
            kind = line[:1]
            if kind == b"\\":  # "\ No newline at end of file"
                continue
            if kind in (b"-", b"+"):
                out.append(line)
            minus, plus = minus - (kind != b"+"), plus - (kind != b"-")
        elif m := re.match(rb"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", line):
            minus, plus = int(m[1] or 1), int(m[2] or 1)
        elif line.startswith(b"diff --git "):
            out.append(line)
    return hashlib.sha256(b"\n".join(out)).hexdigest() if out else None


def load(series):
    try:
        data = json.loads(series.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Error(f"{series}: {e}") from e
    if data.get("schema") != 2:
        raise Error(f"{series}: schema desconhecido")
    return data


def cycle(groups):
    """Um ciclo de requires, como lista de nomes, ou None."""
    state, trail = {}, []

    def visit(name):
        state[name] = "aberto"
        trail.append(name)
        for need in groups.get(name, {}).get("requires", []):
            if state.get(need) == "aberto":
                return [*trail[trail.index(need) :], need]
            if need not in state and (found := visit(need)):
                return found
        state[name] = "fechado"
        trail.pop()
        return None

    return next((found for name in groups if name not in state and (found := visit(name))), None)


def clash(groups, chosen):
    """Um par de grupos que não podem ficar juntos, ou None. Basta um dos dois declarar."""
    for name in sorted(chosen):
        for other in groups[name].get("conflicts", []):
            if other in chosen:
                return name, other
    return None


def choose(data, names):
    """Os grupos pedidos, mais base e tudo o que eles exigem."""
    groups, chosen, queue = data["groups"], {"base"}, list(names)
    while queue:
        name = queue.pop()
        if name not in groups:
            raise Error(f"grupo desconhecido: {name}")
        if name not in chosen:
            chosen.add(name)
            queue += groups[name].get("requires", [])
    if pair := clash(groups, chosen):
        raise Error(f"{pair[0]} e {pair[1]} não podem ficar juntos: {groups[pair[0]].get('why_not', 'veja patches/series.json')}")
    return chosen


def identity(data, chosen, extra=()):
    """Doze dígitos que mudam com os grupos, as bases, os patches e os arquivos de extra."""
    digest = hashlib.sha256()
    for project in data["projects"]:
        used = [p["sha256"] for p in project["patches"] if p["group"] in chosen]
        digest.update(f"{project['path']} {project['base']} {' '.join(used)}\n".encode())
    digest.update((" ".join(sorted(chosen)) + "\n").encode())
    for file in extra:
        digest.update(hashlib.sha256(Path(file).read_bytes()).hexdigest().encode())
    return digest.hexdigest()[:12]


def check_groups(data):
    """Problemas nos grupos e nos perfis."""
    bad, groups = [], data.get("groups", {})
    if "base" not in groups:
        bad.append("falta o grupo base")
    for name, group in groups.items():
        if not re.fullmatch(r"[a-z0-9-]+", name) or not str(group.get("about", "")).strip():
            bad.append(f"grupo {name}: nome inválido ou sem about")
        for key in ("requires", "conflicts"):
            for other in group.get(key, []):
                if other not in groups or other in (name, "base"):
                    bad.append(f"grupo {name}: {key} aponta para {other!r}")
    if bad:
        return bad
    if found := cycle(groups):
        return [f"ciclo entre grupos: {' → '.join(found)}"]
    for name in groups:
        try:
            choose(data, [name])
        except Error as e:
            bad.append(f"grupo {name}: {e}")
    for name, profile in data.get("profiles", {}).items():
        try:
            if not re.fullmatch(r"[a-z0-9-]+", name) or not str(profile.get("about", "")).strip():
                raise Error("nome inválido ou sem about")
            chosen = choose(data, profile.get("groups", []))
            if missing := chosen - {"base", *profile["groups"]}:
                raise Error(f"escreva também o que ele exige: {', '.join(sorted(missing))}")
        except Error as e:
            bad.append(f"perfil {name}: {e}")
    if data.get("profiles", {}).get("reference", {}).get("groups") != []:
        bad.append("o perfil reference tem que existir e não ter grupos opcionais")
    return bad


def check(data, base_dir):
    """Devolve a lista de problemas da série, sem tocar em nenhuma árvore."""
    bad, seen, listed = check_groups(data), {}, set()
    groups = data.get("groups", {})
    for project in data.get("projects", []):
        path = project.get("path", "")
        if not path or path.startswith("/") or ".." in Path(path).parts:
            bad.append(f"caminho inválido: {path!r}")
            continue
        if path in seen:
            bad.append(f"{path}: projeto repetido")
        seen[path] = {p.get("group") for p in project.get("patches", [])}
        if not SHA.fullmatch(project.get("base", "")):
            bad.append(f"{path}: base não é um SHA completo")
        for number, p in enumerate(project.get("patches", []), 1):
            name = p.get("file", "")
            where = f"{path}/{name}"
            file = base_dir / path / name
            listed.add(file)
            if not name.startswith(f"{number:04d}-"):
                bad.append(f"{where}: fora de ordem, esperado {number:04d}-")
            if p.get("group") not in groups:
                bad.append(f"{where}: grupo desconhecido {p.get('group')!r}")
            if p.get("decision") not in DECISIONS:
                bad.append(f"{where}: decisão {p.get('decision')!r}")
            if p.get("group") == "base" and p.get("decision") != "necessário" and not p.get("base_reason"):
                bad.append(f"{where}: patch opcional no grupo base sem explicação")
            for key in ("why", "test", "revert"):
                if not str(p.get(key, "")).strip():
                    bad.append(f"{where}: falta {key}")
            for need in p.get("needs", []):
                if need == path or p.get("group") not in seen.get(need, ()):
                    bad.append(f"{where}: {need} precisa vir antes e ter patches do grupo {p.get('group')}")
            origin = p.get("origin", {})
            if origin.get("kind") not in ORIGINS:
                bad.append(f"{where}: origem {origin.get('kind')!r}")
            elif origin["kind"] != "próprio" and not all(SHA.fullmatch(c) for c in origin.get("commits", []) or [""]):
                bad.append(f"{where}: origem sem SHA completo")
            try:
                raw = file.read_bytes()
            except OSError:
                bad.append(f"{where}: arquivo ausente")
                continue
            if hashlib.sha256(raw).hexdigest() != p.get("sha256"):
                bad.append(f"{where}: sha256 diferente do registrado")
            head = raw[: raw.find(b"\n\n")].decode("utf-8", "replace")
            if not re.match(r"From [0-9a-f]{40} ", head) or "\nFrom: " not in head or "\nSubject: " not in head:
                bad.append(f"{where}: não é a saída de git format-patch")
            for m in re.finditer(rb"^(?:---|\+\+\+) (.+)$", raw, re.M):
                target = m.group(1).strip()
                if target != b"/dev/null" and (not re.match(rb"[ab]/", target) or b".." in target.split(b"/")):
                    bad.append(f"{where}: caminho suspeito no diff: {target.decode(errors='replace')}")
                    break
    for name in seen.get(KERNEL, set()) - {"base"}:
        if not groups.get(name, {}).get("kernel"):
            bad.append(f"grupo {name}: tem patch no kernel, marque kernel: true")
    for name in set(groups) - {"base"} - {g for used in seen.values() for g in used}:
        bad.append(f"grupo {name}: não tem nenhum patch")
    for file in sorted(base_dir.rglob("*.patch")):
        if file not in listed:
            bad.append(f"{file.relative_to(base_dir)}: não está em series.json")
    return bad


def inspect(tree, project, base_dir):
    """Diz quais patches do projeto, de qualquer grupo, já estão na árvore, o que há de fora e o que
    esta ferramenta aplicou de outra versão da série, como depois de um git pull."""
    top = git(tree, "rev-parse", "--show-toplevel")
    if Path(top).resolve() != tree.resolve():
        raise Error("não é a raiz de um projeto Git")
    if git(tree, "status", "--porcelain", "--untracked-files=no"):
        raise Error("há alterações locais, guarde-as antes")
    git_dir = Path(git(tree, "rev-parse", "--absolute-git-dir"))
    if any((git_dir / d).exists() for d in ("rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "MERGE_HEAD")):
        raise Error("há uma operação do Git pela metade")
    base = project["base"]
    if git(tree, "merge-base", "--is-ancestor", base, "HEAD", check=False).returncode:
        raise Error(f"HEAD {git(tree, 'rev-parse', '--short=12', 'HEAD')} não descende da base {base[:12]}")
    commits = git(tree, "rev-list", "--reverse", f"{base}..HEAD").split()
    if len(commits) > 200:
        raise Error(f"HEAD está {len(commits)} commits à frente da base {base[:12]}")
    here, loose = {}, {}
    for c in commits:
        diff = git(tree, "diff-tree", "-p", "--binary", c, check=False).stdout
        here[pid := patch_id(tree, diff)] = c
        loose[changes(diff)] = pid
    state = []
    for p in project["patches"]:
        raw = (base_dir / project["path"] / p["file"]).read_bytes()
        pid = patch_id(tree, raw)
        state.append((p, here.pop(pid if pid in here else loose.get(changes(raw)), None)))
    old = [c for c in here.values() if git(tree, "show", "-s", "--format=%ce", c) == OURS]
    return state, [c for c in here.values() if c not in old], old


def has_group(workspace, path, group, data, base_dir):
    """O projeto já tem todos os patches deste grupo?"""
    project = next(p for p in data["projects"] if p["path"] == path)
    try:
        state, *_ = inspect(workspace / path, project, base_dir)
    except (Error, OSError):
        return False
    return all(commit for p, commit in state if p["group"] == group)


def dependents(workspace, path, data, base_dir):
    """Projetos com um patch aplicado que só funciona com os deste."""
    out = []
    for project in data["projects"]:
        needs = [p for p in project["patches"] if path in p.get("needs", [])]
        if needs and (workspace / project["path"]).is_dir():
            state, *_ = inspect(workspace / project["path"], project, base_dir)
            out += [f"{project['path']} ({p['group']})" for p, commit in state if commit and p in needs]
    return out


def gap(state, groups):
    """Falta um patch antes de outro que já está na árvore. Como a série entra em ordem, só do começo."""
    missing = next((n for n, (p, commit) in enumerate(state) if not commit and p["group"] in groups), len(state))
    return any(commit for _, commit in state[missing:])


def apply_project(workspace, project, groups, exact, data, base_dir):
    tree = workspace / project["path"]
    state, foreign, old = inspect(tree, project, base_dir)
    if foreign:
        raise Error(f"a base avançou ou há {len(foreign)} commit(s) que não são da série, o primeiro é {foreign[0][:12]}")
    if old:
        raise Error(f"há {len(old)} patch(es) de outra versão desta série. Rode revert antes, ou use --switch")
    there = {p["group"] for p, commit in state if commit}
    if exact and (extra := there - groups):
        raise Error(f"a árvore tem {', '.join(sorted(extra))}, que não é do perfil. Rode revert e aplique de novo")
    if pair := clash(data["groups"], there | {g for g in groups if any(p["group"] == g for p in project["patches"])}):
        raise Error(f"{pair[0]} e {pair[1]} não podem ficar juntos. Rode revert e aplique só um")
    todo = [p for p, commit in state if not commit and p["group"] in groups]
    present = sum(1 for _, commit in state if commit)
    if not todo:
        return f"já aplicado ({present})"
    if gap(state, groups):
        raise Error("a série está aplicada pela metade e fora de ordem, use revert e aplique de novo")
    for p in todo:
        for need in p.get("needs", []):
            if not has_group(workspace, need, p["group"], data, base_dir):
                raise Error(f"{p['file']} depende de {need}, que está sem o grupo {p['group']}")
    before = git(tree, "rev-parse", "HEAD")
    if git(tree, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.decode().strip() != BRANCH:
        if not git(tree, "show-ref", "--verify", "--quiet", f"refs/heads/{BRANCH}", check=False).returncode:
            if git(tree, "rev-parse", f"refs/heads/{BRANCH}") != before:
                raise Error(f"já existe uma branch {BRANCH} em outro commit")
            git(tree, "checkout", "-q", BRANCH)
        else:
            git(tree, "checkout", "-q", "-b", BRANCH)
    for p in todo:
        r = git(tree, "am", "--quiet", "--keep-cr", "--committer-date-is-author-date",
                str((base_dir / project["path"] / p["file"]).resolve()), check=False)
        if r.returncode:
            git(tree, "am", "--abort", check=False)
            git(tree, "reset", "-q", "--keep", before)
            lines = (r.stderr + r.stdout).decode(errors="replace").strip().splitlines()
            raise Error(f"conflito em {p['file']}, projeto devolvido a {before[:12]}: {lines[0] if lines else ''}")
    return f"aplicados {len(todo)}, já estavam {present}, HEAD {git(tree, 'rev-parse', '--short=12', 'HEAD')}"


def revert_project(workspace, project, data, base_dir):
    tree = workspace / project["path"]
    state, foreign, old = inspect(tree, project, base_dir)
    if foreign:
        raise Error(f"há {len(foreign)} commit(s) que não são da série, não vou removê-los")
    if not old and not any(commit for _, commit in state):
        return "nada a desfazer"
    users = dependents(workspace, project["path"], data, base_dir)
    if users:
        raise Error(f"desfaça antes {', '.join(users)}, que depende deste projeto")
    git(tree, "reset", "-q", "--keep", project["base"])
    return f"de volta a {project['base'][:12]}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--series", type=Path, default=ROOT / "patches" / "series.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("list", help="mostra os grupos e os perfis")
    for name in ("status", "apply", "revert", "id", "groups"):
        s = sub.add_parser(name)
        if name in ("status", "apply", "revert"):
            s.add_argument("--workspace", type=Path, required=True)
            s.add_argument("--project", action="append", help="limita a estes caminhos")
        if name in ("apply", "id", "groups"):
            s.add_argument("--profile", help="os grupos deste perfil, e só eles")
            s.add_argument("--group", action="append", default=[], help="grupo opcional, além de base e do perfil")
        if name == "apply":
            s.add_argument("--switch", action="store_true", help="com --profile, desfaz antes os projetos que não podem só ganhar patches no fim")
        if name == "groups":
            s.add_argument("--kernel", action="store_true", help="só os que mudam o kernel ou a configuração dele")
        if name == "id":
            s.add_argument("--extra", type=Path, action="append", default=[], help="outro arquivo que faz parte da identidade")
    args = ap.parse_args()
    try:
        data = load(args.series)
        base_dir = args.series.resolve().parent
        bad = check(data, base_dir)
        for line in bad:
            print(f"ERRO  {line}")
        if bad:
            return 2
        total = sum(len(p["patches"]) for p in data["projects"])
        if args.cmd == "check":
            print(f"OK    {total} patches em {len(data['projects'])} projetos")
            return 0
        if args.cmd == "list":
            for name, g in data["groups"].items():
                extra = "".join(f" [{word} {', '.join(g[key])}]" for key, word in (("requires", "exige"), ("conflicts", "exclui")) if g.get(key))
                print(f"{name:16} {sum(p['group'] == name for q in data['projects'] for p in q['patches']):3}  {g['about']}{extra}")
            for name, p in data["profiles"].items():
                print(f"perfil {name}: {' '.join(p['groups']) or 'só base'}. {p['about']}")
            return 0
        profile = getattr(args, "profile", None)
        if profile and profile not in data["profiles"]:
            raise Error(f"perfil desconhecido: {profile}. Há {', '.join(data['profiles'])}")
        groups = choose(data, [*(data["profiles"][profile]["groups"] if profile else []), *getattr(args, "group", [])])
        if args.cmd == "id":
            print(identity(data, groups, args.extra))
            return 0
        if args.cmd == "groups":
            print(" ".join(name for name, g in data["groups"].items() if name in groups - {"base"} and (g.get("kernel") or not args.kernel)))
            return 0
        if args.cmd != "apply":
            groups = set(data["groups"])
        if len(getattr(args, "group", [])) + bool(profile) and args.cmd == "apply":
            print(f"      grupos: {' '.join(name for name in data['groups'] if name in groups)}")
        projects = [p for p in data["projects"] if not args.project or p["path"] in args.project]
        if args.project and len(projects) != len(set(args.project)):
            raise Error("projeto fora da série")
    except Error as e:
        print(f"ERRO  {e}")
        return 2
    failed = 0
    if args.cmd == "revert":  # quem depende sai primeiro
        projects.reverse()
    if getattr(args, "switch", False) and profile:
        for project in reversed(projects):
            try:
                state, _, old = inspect(args.workspace / project["path"], project, base_dir)
                if old or any(commit and p["group"] not in groups for p, commit in state) or gap(state, groups):
                    print(f"OK    {project['path']}: {revert_project(args.workspace, project, data, base_dir)}, para trocar de perfil")
            except (Error, OSError):
                pass  # o motivo aparece de novo na aplicação
    for project in projects:
        tree = args.workspace / project["path"]
        # Com perfil, um projeto só de grupos opcionais é visitado para ver se não sobrou um de outro perfil.
        if args.cmd == "apply" and not any(p["group"] in groups for p in project["patches"]) and not (profile and tree.is_dir()):
            continue
        try:
            if not tree.is_dir():
                raise Error("projeto ausente do workspace")
            if args.cmd == "apply":
                message = apply_project(args.workspace, project, groups, bool(profile), data, base_dir)
            elif args.cmd == "revert":
                message = revert_project(args.workspace, project, data, base_dir)
            else:
                state, foreign, old = inspect(tree, project, base_dir)
                count = {}
                for p, commit in state:
                    done, all_ = count.get(p["group"], (0, 0))
                    count[p["group"]] = (done + bool(commit), all_ + 1)
                message = ", ".join(f"{g} {done}/{all_}" for g, (done, all_) in count.items())
                message += f", {len(foreign)} commit(s) de fora" if foreign else ""
                message += f", {len(old)} patch(es) de outra versão da série" if old else ""
            print(f"OK    {project['path']}: {message}")
        except Error as e:
            failed = 1
            print(f"FALHA {project['path']}: {e}")
    return failed


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    sys.exit(main())
