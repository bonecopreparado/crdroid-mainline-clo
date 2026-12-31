#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confere, aplica e desfaz as séries de patches de patches/series.json.

    tools/patches.py check
    tools/patches.py status --workspace ~/android/r8q-crdroid
    tools/patches.py apply  --workspace ~/android/r8q-crdroid [--group udfps ...]
    tools/patches.py revert --workspace ~/android/r8q-crdroid

`check` não usa rede nem árvore Android. `apply` só trabalha em projeto limpo e
na base registrada, reconhece patches que já estão lá e, no primeiro conflito,
desfaz o que fez naquele projeto. Os outros projetos seguem, menos os que
dependem do que falhou (campo needs).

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
SHA = re.compile(r"[0-9a-f]{40}")
DECISIONS = {"necessário", "opcional"}
ORIGINS = {"próprio", "cherry-pick", "revert"}
# git am sem hooks nem assinatura e com committer fixo: o resultado não pode depender
# da máquina. O autor de cada patch continua o original.
GIT = ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0",
       "-c", "committer.name=r8q-crdroid", "-c", "committer.email=patches@r8q.invalid"]  # fmt: skip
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


def load(series):
    try:
        data = json.loads(series.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Error(f"{series}: {e}") from e
    if data.get("schema") != 1:
        raise Error(f"{series}: schema desconhecido")
    return data


def check(data, base_dir):
    """Devolve a lista de problemas da série, sem tocar em nenhuma árvore."""
    bad, seen, listed = [], {}, set()
    groups = data.get("groups", {})
    if "base" not in groups:
        bad.append("falta o grupo base")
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
            if p.get("group") == "base" and p.get("decision") != "necessário" and not p.get("kept_with_range"):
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
    for file in sorted(base_dir.rglob("*.patch")):
        if file not in listed:
            bad.append(f"{file.relative_to(base_dir)}: não está em series.json")
    return bad


def inspect(tree, project, base_dir):
    """Diz quais patches do projeto, de qualquer grupo, já estão na árvore e o que há de fora."""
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
    here = {}
    for c in commits:
        diff = git(tree, "diff-tree", "-p", "--binary", c, check=False).stdout
        here[patch_id(tree, diff)] = c
    state = []
    for p in project["patches"]:
        pid = patch_id(tree, (base_dir / project["path"] / p["file"]).read_bytes())
        state.append((p, here.pop(pid, None)))
    return state, list(here.values())


def has_group(workspace, path, group, data, base_dir):
    """O projeto já tem todos os patches deste grupo?"""
    project = next(p for p in data["projects"] if p["path"] == path)
    try:
        state, _ = inspect(workspace / path, project, base_dir)
    except (Error, OSError):
        return False
    return all(commit for p, commit in state if p["group"] == group)


def dependents(workspace, path, data, base_dir):
    """Projetos com um patch aplicado que só funciona com os deste."""
    out = []
    for project in data["projects"]:
        needs = [p for p in project["patches"] if path in p.get("needs", [])]
        if needs and (workspace / project["path"]).is_dir():
            state, _ = inspect(workspace / project["path"], project, base_dir)
            out += [f"{project['path']} ({p['group']})" for p, commit in state if commit and p in needs]
    return out


def apply_project(workspace, project, groups, data, base_dir):
    tree = workspace / project["path"]
    state, foreign = inspect(tree, project, base_dir)
    if foreign:
        raise Error(f"a base avançou ou há {len(foreign)} commit(s) que não são da série, o primeiro é {foreign[0][:12]}")
    todo = [p for p, commit in state if not commit and p["group"] in groups]
    present = sum(1 for _, commit in state if commit)
    if not todo:
        return f"já aplicado ({present})"
    if any(commit for _, commit in state[state.index((todo[0], None)):]):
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
    state, foreign = inspect(tree, project, base_dir)
    if foreign:
        raise Error(f"há {len(foreign)} commit(s) que não são da série, não vou removê-los")
    if not any(commit for _, commit in state):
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
    for name in ("status", "apply", "revert"):
        s = sub.add_parser(name)
        s.add_argument("--workspace", type=Path, required=True)
        s.add_argument("--project", action="append", help="limita a estes caminhos")
        if name == "apply":
            s.add_argument("--group", action="append", default=[], help="grupo opcional, além de base")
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
        groups = {"base", *getattr(args, "group", [])}
        if groups - set(data["groups"]):
            raise Error(f"grupo desconhecido: {', '.join(sorted(groups - set(data['groups'])))}")
        projects = [p for p in data["projects"] if not args.project or p["path"] in args.project]
        if args.project and len(projects) != len(set(args.project)):
            raise Error("projeto fora da série")
    except Error as e:
        print(f"ERRO  {e}")
        return 2
    failed = 0
    if args.cmd == "revert":  # quem depende sai primeiro
        projects.reverse()
    for project in projects:
        tree = args.workspace / project["path"]
        if args.cmd == "apply" and not any(p["group"] in groups for p in project["patches"]):
            continue
        try:
            if not tree.is_dir():
                raise Error("projeto ausente do workspace")
            if args.cmd == "apply":
                message = apply_project(args.workspace, project, groups, data, base_dir)
            elif args.cmd == "revert":
                message = revert_project(args.workspace, project, data, base_dir)
            else:
                state, foreign = inspect(tree, project, base_dir)
                count = {}
                for p, commit in state:
                    done, all_ = count.get(p["group"], (0, 0))
                    count[p["group"]] = (done + bool(commit), all_ + 1)
                message = ", ".join(f"{g} {done}/{all_}" for g, (done, all_) in count.items())
                message += f", {len(foreign)} commit(s) de fora" if foreign else ""
            print(f"OK    {project['path']}: {message}")
        except Error as e:
            failed = 1
            print(f"FALHA {project['path']}: {e}")
    return failed


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    sys.exit(main())
