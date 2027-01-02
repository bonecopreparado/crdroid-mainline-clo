#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Busca pelo SHA os commits do manifesto congelado que o `repo sync` não trouxe.

    tools/fetch_pinned.py ~/android-r8q

O `repo sync -c` só baixa a ponta da branch. Quando o dono reescreve o histórico, o commit fixado
sai da branch, e o sync termina em "not a valid SHA1". O servidor costuma guardar o commit, e dá
para pedir por ele. Rode depois do erro e repita a etapa sync. Não apaga nem troca nada.

Saída: 0 tudo presente, 1 algum projeto falhou ou não existe no workspace.
"""
import argparse
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LOCK = Path(__file__).resolve().parent.parent / "manifests/lock"


def projects(lock):
    """(pasta, endereço, SHA) de cada projeto com commit fixo. Tag e branch o repo já resolve."""
    root = ElementTree.parse(lock).getroot()
    remotes = {r.get("name"): r.get("fetch") for r in root.findall("remote")}
    default = root.find("default").get("remote")
    for p in root.findall("project"):
        sha, name = p.get("revision") or "", p.get("name")
        if len(sha) != 40:
            continue
        # O manifesto do crDroid vem do GitHub, e ".." é relativo a ele
        base = urllib.parse.urljoin("https://github.com/crdroidandroid/", remotes[p.get("remote") or default])
        yield p.get("path") or name, base.rstrip("/") + "/" + name, sha


def fix(workspace, path, url, sha):
    repo = workspace / ".repo/projects" / f"{path}.git"
    if not repo.is_dir():
        return f"AUSENTE {path}"

    def has():
        return subprocess.run(["git", "-C", repo, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0

    if has():
        return ""
    run = subprocess.run(["git", "-C", repo, "fetch", "--no-tags", url, sha], capture_output=True, text=True)
    return f"OK {path}" if has() else f"FALHOU {path}: {run.stderr.strip()[-200:]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--lock", type=Path, default=sorted(LOCK.glob("*.xml"))[-1])
    args = parser.parse_args()
    if not (args.workspace / ".repo").is_dir():
        sys.exit(f"ERRO  {args.workspace} não é um checkout do repo")
    with ThreadPoolExecutor(6) as pool:
        out = [line for line in pool.map(lambda p: fix(args.workspace, *p), projects(args.lock)) if line]
    print(*out, sep="\n")
    bad = sum(not line.startswith("OK ") for line in out)
    print(f"{len(out) - bad} buscados, {bad} com problema")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
