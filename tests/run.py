#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Roda tudo o que não precisa de rede, aparelho nem checkout do Android.

    tests/run.py [-j N]

Compila os scripts, confere o manifesto e a série e roda cada tests/test_*.py em um
processo. Sai com 1 se algo falhar e mostra a saída só do que falhou.
"""
import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = [sys.executable, "-B"]


def run(item):
    r = subprocess.run(item[1], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return item[0], r.returncode, r.stdout.decode(errors="replace")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args()
    scripts = [str(p.relative_to(ROOT)) for d in ("tools", "tests") for p in sorted((ROOT / d).rglob("*.py"))]
    compiled = "import sys\nfor p in sys.argv[1:]: compile(open(p, encoding='utf-8').read(), p, 'exec')"
    jobs = [
        ("sintaxe", [sys.executable, "-W", "error", "-c", compiled, *scripts]), ("manifesto", [*PY, "tools/check_sources.py"]),
        ("série", [*PY, "tools/patches.py", "check"]), *((p.stem, [*PY, str(p)]) for p in sorted((ROOT / "tests").glob("test_*.py"))),
    ]  # fmt: skip
    failed = total = 0
    with concurrent.futures.ThreadPoolExecutor(max(args.j, 1)) as pool:
        for name, code, out in pool.map(run, jobs):
            count = re.search(r"^Ran (\d+) test", out, re.M)
            skipped = re.search(r"skipped=(\d+)", out)
            # Um arquivo de teste que não roda nenhum teste também é falha.
            bad = code != 0 or (name.startswith("test_") and not (count and int(count[1])))
            failed += bad
            total += int(count[1]) if count else 0
            print(f"{'FALHA' if bad else 'OK   '} {name}{f': {count[1]} testes' if count else ''}{f', {skipped[1]} pulados' if skipped else ''}")
            if bad:
                print(out)
    print(f"\n{total} testes, {failed} falha(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
