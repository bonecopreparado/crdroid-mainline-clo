#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Troca as branches de um manifesto por SHAs, sem precisar do checkout.

"repo manifest -r" exige os 1283 projetos sincronizados. Este script pergunta a
ponta de cada branch ao servidor (git ls-remote) e grava o mesmo tipo de arquivo.
Projetos presos a uma tag ficam como estão.

  freeze_manifest.py planned.xml lock.xml

Para usar o resultado, copie-o para .repo/manifests/ e rode
"repo sync -m lock.xml". Precisa de rede. Só lê os servidores.

Se um servidor não responder, nada é gravado (código 1). Com --allow-unresolved
o arquivo sai com esses projetos ainda na branch e um comentário em cada um; o
código é 3 e check_sources.py --effective continua a recusá-lo.
"""

import argparse
import concurrent.futures
import pathlib
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET

SHA = re.compile(r"[0-9a-f]{40}")


def tip(url, ref, tries=3):
    for n in range(tries):
        r = subprocess.run(["git", "ls-remote", "--exit-code", url, ref], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return r.stdout.split()[0]
        if r.returncode == 2:  # o servidor respondeu, a branch não existe
            break
        time.sleep(2**n)
    raise RuntimeError(f"{url} {ref}: {r.stderr.strip() or 'a branch não existe'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("manifest", type=pathlib.Path)
    ap.add_argument("output", type=pathlib.Path)
    ap.add_argument("--manifest-url", default="https://github.com/crdroidandroid/android", help="para remotes relativos")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--allow-unresolved", action="store_true", help="grava também o que não foi possível congelar")
    args = ap.parse_args()
    if args.output.exists():
        sys.exit(f"{args.output} já existe")

    tree = ET.parse(args.manifest)
    root = tree.getroot()
    remotes = {r.get("name"): r for r in root.findall("remote")}
    default = root.find("default")
    todo, tags = [], 0
    for p in root.findall("project"):
        name = p.get("remote") or default.get("remote")
        remote = remotes[name]
        ref = p.get("revision") or remote.get("revision") or default.get("revision")
        if SHA.fullmatch(ref):
            continue
        if ref.startswith("refs/tags/"):
            p.set("revision", ref)
            tags += 1
            continue
        ref = ref if ref.startswith("refs/") else f"refs/heads/{ref}"
        base = urllib.parse.urljoin(args.manifest_url.rstrip("/"), remote.get("fetch") + "/")
        todo.append((p, base.rstrip("/") + "/" + p.get("name"), ref))

    errors = []
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        jobs = {pool.submit(tip, url, ref): (p, ref) for p, url, ref in todo}
        for job in concurrent.futures.as_completed(jobs):
            p, ref = jobs[job]
            try:
                p.set("revision", job.result())
                p.set("upstream", ref)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                errors.append(f"{p.get('path') or p.get('name')}: {e}")
                p.insert(0, ET.Comment(" NÃO CONGELADO: o servidor não respondeu "))
    if errors:
        print("não foi possível congelar:\n  " + "\n  ".join(sorted(errors)), file=sys.stderr)
        if not args.allow_unresolved:
            return 1
    stamp = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())
    root.insert(0, ET.Comment(f" Pontas lidas com git ls-remote em {stamp} "))
    ET.indent(tree)
    tree.write(args.output, encoding="UTF-8", xml_declaration=True)
    print(f"{len(todo) - len(errors)} branches congeladas, {tags} projetos em tags, {len(errors)} sem resposta")
    return 3 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
