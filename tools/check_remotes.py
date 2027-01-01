#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pergunta aos servidores se cada SHA fixado ainda pode ser baixado.

    tools/check_remotes.py            # tudo que segue branch no último lock
    tools/check_remotes.py --jobs 4

Projeto preso a uma tag do Android fica de fora. Uma branch que avançou é só aviso: a reprodução usa o SHA. Uma branch reescrita
pode levar o SHA junto, então ele é buscado de verdade quando não é mais a
ponta. Só lê. Precisa de rede e não faz parte da verificação dos PRs, porque um
servidor fora do ar não é culpa da mudança.

Saída: 0 tudo disponível, 1 algum SHA sumiu, 3 algum servidor não respondeu.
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
GONE = ("not our ref", "not found", "remote error: upload-pack: not", "does not appear to be a git repository", "could not read Username")


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True, timeout=180)


def attempt(*args, cwd=None, tries=3, wait=2):
    """Repete o que parece falha de rede. Uma recusa do servidor é resposta."""
    for n in range(tries):
        r = git(*args, cwd=cwd)
        if r.returncode in (0, 2) or any(g in r.stderr for g in GONE):
            return r
        if n + 1 < tries:
            time.sleep(wait * 2**n)
    raise ConnectionError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"git saiu com {r.returncode}")


def check(url, branch, sha):
    """Devolve (situação, detalhe): ok, avançou ou sumiu."""
    r = attempt("ls-remote", "--exit-code", url, f"refs/heads/{branch}")
    if r.returncode == 0 and r.stdout.split()[0] == sha:
        return "ok", branch
    state = f"{branch} está em {r.stdout[:12]}" if r.returncode == 0 else f"a branch {branch} não existe mais"
    with tempfile.TemporaryDirectory(prefix="r8q-sha-") as tmp:
        git("init", "-q", "--bare", cwd=tmp)
        r = attempt("fetch", "-q", "--depth=1", "--filter=tree:0", url, sha, cwd=tmp)
    return ("avançou" if r.returncode == 0 else "sumiu"), state


def targets(lock, manifest_url):
    root = ElementTree.parse(lock).getroot()
    remotes = {r.get("name"): r.get("fetch") for r in root.findall("remote")}
    default = root.find("default").get("remote")
    for p in root.findall("project"):
        if p.get("upstream") and re.fullmatch(r"[0-9a-f]{40}", p.get("revision")):
            base = urllib.parse.urljoin(manifest_url.rstrip("/"), remotes[p.get("remote") or default] + "/")
            url = base.rstrip("/") + "/" + p.get("name")
            yield p.get("path") or p.get("name"), url, p.get("upstream").removeprefix("refs/heads/"), p.get("revision")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", type=Path, default=max((ROOT / "manifests/lock").glob("*.xml")))
    ap.add_argument("--manifest-url", default="https://github.com/crdroidandroid/android", help="para remotes relativos")
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args()
    todo = list(targets(args.lock, args.manifest_url))
    count = dict.fromkeys(("ok", "avançou", "sumiu", "sem resposta"), 0)
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        jobs = [(path, sha, pool.submit(check, url, branch, sha)) for path, url, branch, sha in todo]
        for path, sha, job in jobs:
            try:
                state, detail = job.result()
            except (ConnectionError, subprocess.TimeoutExpired) as e:
                state, detail = "sem resposta", str(e)[:160]
            count[state] += 1
            if state != "ok":
                print(f"{state.upper():12} {path} {sha[:12]}: {detail}")
    print(", ".join(f"{n} {k}" for k, n in count.items()))
    return 1 if count["sumiu"] else 3 if count["sem resposta"] else 0


if __name__ == "__main__":
    sys.exit(main())
