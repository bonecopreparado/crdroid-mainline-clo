#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pergunta aos servidores se cada SHA fixado ainda pode ser baixado.

    tools/check_remotes.py                                    # tudo que segue branch no último lock
    tools/check_remotes.py --project kernel/mainline/sm8250   # só estes, e as tags também

Projeto preso a uma tag do Android fica de fora, a não ser que venha em --project. Uma branch que
avançou é só aviso: a reprodução usa o SHA. Uma branch reescrita pode levar o SHA junto, então ele é
buscado de verdade quando não é mais a ponta. Só lê. Precisa de rede e não faz parte da verificação
dos PRs, porque um servidor fora do ar não é culpa da mudança.

O que dá errado cai em três casos. "sumiu": o servidor respondeu e não tem o commit. "sem acesso": o
servidor pediu login ou recusou, e o GitHub também responde assim quando o repositório foi apagado.
"sem resposta": rede, proxy, DNS ou servidor fora do ar.

Saída: 0 tudo disponível, 1 algum SHA sumiu, 4 algum sem acesso, 3 algum servidor não respondeu.
"""

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
PROXY = "CONNECT tunnel failed"  # um 403 do proxy é rede, não permissão
DENIED = ("could not read Username", "Authentication failed", "Access denied", "Permission denied", "Repository not found", "error: 401", "error: 403")
GONE = ("not our ref", "not found", "remote error: upload-pack: not", "does not appear to be a git repository", "couldn't find remote ref")


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True, timeout=180)


def attempt(*args, cwd=None, tries=3, wait=2):
    """Repete o que parece falha de rede. Uma recusa do servidor é resposta."""
    for n in range(tries):
        r = git(*args, cwd=cwd)
        if PROXY not in r.stderr and any(d in r.stderr for d in DENIED):
            raise PermissionError(last(r.stderr))
        if r.returncode in (0, 2) or any(g in r.stderr for g in GONE):
            return r
        if n + 1 < tries:
            time.sleep(wait * 2**n)
    raise ConnectionError(last(r.stderr) or f"git saiu com {r.returncode}")


def last(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return next((line for line in lines if line.startswith(("fatal:", "remote:"))), lines[-1] if lines else "").strip()[:160]


def check(url, branch, sha):
    """Devolve (situação, detalhe): ok, avançou ou sumiu."""
    if branch is None:  # o lock fixa uma tag, não um SHA
        r = attempt("ls-remote", "--exit-code", url, sha)
        return ("ok" if r.returncode == 0 and r.stdout.strip() else "sumiu"), sha
    r = attempt("ls-remote", "--exit-code", url, f"refs/heads/{branch}")
    if r.returncode == 0 and r.stdout.split()[0] == sha:
        return "ok", branch
    state = f"{branch} está em {r.stdout[:12]}" if r.returncode == 0 else f"a branch {branch} não existe mais"
    with tempfile.TemporaryDirectory(prefix="r8q-sha-") as tmp:
        git("init", "-q", "--bare", cwd=tmp)
        r = attempt("fetch", "-q", "--depth=1", "--filter=tree:0", url, sha, cwd=tmp)
    return ("avançou" if r.returncode == 0 else "sumiu"), state


def targets(lock, manifest_url, only=()):
    root = ElementTree.parse(lock).getroot()
    remotes = {r.get("name"): r.get("fetch") for r in root.findall("remote")}
    default = root.find("default").get("remote")
    for p in root.findall("project"):
        path, tag = p.get("path") or p.get("name"), not (p.get("upstream") and re.fullmatch(r"[0-9a-f]{40}", p.get("revision")))
        if path in only or not only and not tag:
            base = urllib.parse.urljoin(manifest_url.rstrip("/"), remotes[p.get("remote") or default] + "/")
            yield path, base.rstrip("/") + "/" + p.get("name"), None if tag else p.get("upstream").removeprefix("refs/heads/"), p.get("revision")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", type=Path, default=max((ROOT / "manifests/lock").glob("*.xml")))
    ap.add_argument("--manifest-url", default="https://github.com/crdroidandroid/android", help="para remotes relativos")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--project", action="append", default=[], metavar="CAMINHO", help="só estes projetos")
    args = ap.parse_args()
    todo = list(targets(args.lock, args.manifest_url, args.project))
    if unknown := set(args.project) - {path for path, *_ in todo}:
        ap.error(f"não está no manifesto: {', '.join(sorted(unknown))}")
    count = dict.fromkeys(("ok", "avançou", "sumiu", "sem acesso", "sem resposta"), 0)
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        jobs = [(path, sha, pool.submit(check, url, branch, sha)) for path, url, branch, sha in todo]
        for path, sha, job in jobs:
            try:
                state, detail = job.result()
            except PermissionError as e:
                state, detail = "sem acesso", str(e)
            except (ConnectionError, subprocess.TimeoutExpired) as e:
                state, detail = "sem resposta", str(e)[:160]
            count[state] += 1
            if state != "ok":
                print(f"{state.upper():12} {path} {sha[:12]}: {detail}")
    print(", ".join(f"{n} {k}" for k, n in count.items()))
    return 1 if count["sumiu"] else 4 if count["sem acesso"] else 3 if count["sem resposta"] else 0


if __name__ == "__main__":
    sys.exit(main())
