#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Põe a zram e o reclaim de um kernel sob pressão em uma VM e confere cada página.

    run_mem.py --kernel-out out-vm
    run_mem.py --kernel-out out-debug --part integridade --visits 12000   # com KASAN

A zram fica como no r8q: LZ4, metade da RAM e page-cluster 0. As partes estão explicadas em mem.c.
"integridade" vale por si: uma página trocada reprova. As outras só servem para comparar dois
kernels. "custo" e "inversao" contam instruções, saem iguais a cada rodada e não enxergam cache nem
DDR. "refault" conta páginas relidas e roda com oito sorteios, porque a ordem do kswapd varia. Para
comparar dois kernels use --base: a sequência de apps é a mesma, então o teste é pareado.
"""

import argparse
import concurrent.futures
import json
import math
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile

import run_vm
from run_vm import HERE, cpio, run

PAGE, APPS, MEDIA = 4096, 8, 24
SEEDS = tuple(range(1, 9))
PARTS = ("integridade", "custo", "inversao", "refault", "sonda")
MASK = (1 << 64) - 1


def mix(x):
    """O mesmo misturador de mem.c, para o conteúdo do disco poder ser conferido lá dentro."""
    x ^= x >> 30
    x = x * 0xBF58476D1CE4E5B9 & MASK
    x ^= x >> 27
    x = x * 0x94D049BB133111EB & MASK
    return x ^ x >> 31


def disk(tmp, app_mb=8, media_mb=2):
    """Imagem erofs com os arquivos dos apps e a mídia que passa uma vez."""
    root = tmp / "disco"
    root.mkdir()
    for name, owner, size in (*((f"app{i}", i, app_mb) for i in range(APPS)), *((f"midia{i}", 50 + i, media_mb) for i in range(MEDIA))):
        with (root / name).open("wb") as f:
            for page in range(size * 256):
                f.write(struct.pack("<Q", mix(owner << 32 | page)) * (PAGE // 8))
    image = tmp / "disco.erofs"
    run(["mkfs.erofs", "-T0", image, root])
    return image


def parse(log):
    tests = [dict(zip(("name", "state", "detail"), m)) for m in re.findall(r"^TEST (\S+) (PASS|FAIL|SKIP) ?([^\r\n]*)", log, re.M)]
    values = {name: {"value": float(value), "unit": unit.strip()} for name, value, unit in re.findall(r"^MEDE (\S+) (-?[\d.]+) ([^\r\n]*)", log, re.M)}
    if not any(t["name"] == "fim" for t in tests):
        tests.append({"name": "fim", "state": "FAIL", "detail": "a VM parou antes do fim"})
    bad = re.findall(r"^.*(?:CFI failure|BUG:|Oops|Kernel panic|WARNING: |rcu: INFO|Bad page state|unreferenced object|VM_WARN).*$", log, re.M)
    tests.append({"name": "sem-oops", "state": "FAIL" if bad else "PASS", "detail": "; ".join(b.strip() for b in bad[:3]) or "nenhum"})
    return tests, values


def average(values):
    """Junta os sorteios do refault em uma média e guarda cada um: a sequência de apps muda com o
    sorteio, então dois kernels se comparam sorteio a sorteio."""
    out, groups = {}, {}
    for name, v in values.items():
        m = re.fullmatch(r"(.+)-(\d)", name)
        if m and int(m[2]) in SEEDS:
            groups.setdefault(m[1], {})[m[2]] = v
        else:
            out[name] = v
    for name, found in groups.items():
        numbers = {seed: v["value"] for seed, v in found.items()}
        out[name] = {"value": sum(numbers.values()) / len(numbers), "unit": next(iter(found.values()))["unit"], "seeds": numbers}
    return out


def compare(new, old):
    """Uma linha por medida: quanto mudou e, no refault, em quantos sorteios foi para o mesmo lado."""
    out = []
    for name, v in new.items():
        if name not in old or not old[name]["value"]:
            continue
        change = 100 * (v["value"] / old[name]["value"] - 1)
        line = f"{name}: {old[name]['value']:g} → {v['value']:g} ({change:+.1f}%)"
        if "seeds" in v and "seeds" in old[name]:
            pairs = [(v["seeds"][s], old[name]["seeds"][s]) for s in v["seeds"] if s in old[name]["seeds"]]
            less, more = sum(a < b for a, b in pairs), sum(a > b for a, b in pairs)
            n = less + more
            p = min(1.0, 2 * sum(math.comb(n, k) for k in range(min(less, more) + 1)) / 2**n) if n else 1.0
            line += f", menor em {less} de {n} sorteios, p={p:.3f}"
        out.append(line)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--kernel-out", type=pathlib.Path, required=True, help="saída do Kbuild com a Image")
    ap.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    ap.add_argument("--memory", type=int, default=512, help="MB de RAM da VM")
    ap.add_argument("--visits", type=int, default=20000, help="visitas de cada processo em integridade")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--jobs", type=int, default=2, help="VMs ao mesmo tempo")
    ap.add_argument("--part", action="append", choices=PARTS, help="só estas partes; o padrão é todas")
    ap.add_argument("--log", type=pathlib.Path)
    ap.add_argument("--json", type=pathlib.Path)
    ap.add_argument("--base", type=pathlib.Path, help="o --json de outro kernel, para comparar")
    args = ap.parse_args()
    parts = [p for p in PARTS if not args.part or p in args.part]
    with tempfile.TemporaryDirectory(prefix="r8q-mem-") as d:
        tmp = pathlib.Path(d)
        init, initramfs = tmp / "init", tmp / "initramfs.cpio"
        for source, binary in ((HERE / "mem.c", init), (HERE.parents[1] / "tools/mem_probe.c", tmp / "sonda")):
            run([args.cc, "-O2", "-static", "-Wall", "-o", binary, source, "-lpthread"])
        initramfs.write_bytes(cpio([("dev", 0o40755, b""), ("proc", 0o40755, b""), ("sys", 0o40755, b""), ("disco", 0o40755, b""), ("init", 0o100755, init.read_bytes()),
                                    ("sonda", 0o100755, (tmp / "sonda").read_bytes())]))  # fmt: skip
        image = disk(tmp) if "refault" in parts else None

        def boot(job):
            part, value = job
            # Com -icount o QEMU usa uma thread só. As outras partes têm as quatro CPUs de verdade.
            cpus = {"custo": 1, "inversao": 2}.get(part, 4)
            cmd = ["qemu-system-aarch64", "-M", run_vm.MACHINE, "-cpu", "cortex-a76", "-smp", str(cpus), "-m", str(args.memory), "-nographic", "-nic", "none", "-no-reboot",
                   "-kernel", args.kernel_out.resolve() / "arch/arm64/boot/Image", "-initrd", initramfs,
                   "-append", f"console=ttyAMA0 loglevel=4 panic=-1 rdinit=/init r8qmem.parte={part} r8qmem.valor={value}"]  # fmt: skip
            if part in ("custo", "inversao"):
                cmd += ["-icount", "shift=0,sleep=off", "-seed", "1"]
            if part == "refault":
                cmd += ["-drive", f"file={image},format=raw,if=none,id=d,read-only=on", "-device", "virtio-blk-device,drive=d"]
            return run_vm.start(cmd, args.timeout)

        jobs = [job for p in parts for job in ([(p, s) for s in SEEDS] if p == "refault" else [(p, args.visits if p == "integridade" else 0)])]
        with concurrent.futures.ThreadPoolExecutor(min(args.jobs, os.cpu_count() or 1)) as pool:
            outcome = list(pool.map(boot, jobs))
    if args.log:
        args.log.write_text("".join(f"===== {part} {value} =====\n{log}\n" for (part, value), (log, _) in zip(jobs, outcome)))
    tests, values = [], {}
    for (part, value), (log, late) in zip(jobs, outcome):
        found, measured = parse(log.replace("\r", ""))
        names = {t["name"] for t in tests}
        tests += [dict(t, name=f"{t['name']}-{part}-{value}" if t["name"] in names else t["name"], detail=t["detail"] + (" (tempo esgotado)" if late and t["state"] == "FAIL" else ""))
                  for t in found if t["name"] not in names or t["state"] != "PASS"]  # fmt: skip
        values.update(measured)
    values = average(values)
    for t in tests:
        print(f"{t['state']:5} {t['name']}: {t['detail']}")
    for name, v in values.items():
        print(f"MEDE  {name}: {v['value']:g} {v['unit']}" + (f" ({', '.join(f'{n:g}' for n in v['seeds'].values())})" if "seeds" in v else ""))
    if args.base:
        print("\nContra a base:", *compare(values, json.loads(args.base.read_text())["values"]), sep="\n  ")
    failed = [t for t in tests if t["state"] == "FAIL"]
    print(f"\n{len(tests)} verificações, {len(failed)} falhas")
    if args.json:
        args.json.write_text(json.dumps({"tests": tests, "values": values}, indent=2, ensure_ascii=False) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.SubprocessError as e:
        sys.exit(f"falhou: {e}")
