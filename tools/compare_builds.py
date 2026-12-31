#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compara duas saídas do kernel e explica o que difere (experimento C0).

    tools/compare_builds.py out1/obj/KERNEL_OBJ out2/obj/KERNEL_OBJ

Compara Image, DTB, configuração, símbolos e o conteúdo de cada módulo. O build
ID depende da pasta de saída e o debug guarda esse caminho: os dois são
ignorados e contados. Qualquer outra diferença reprova.

Saída: 0 equivalentes, 1 há diferença sem explicação, 2 falta arquivo.
"""
import argparse
import re
import struct
import sys
from pathlib import Path

NOTE = re.compile(rb"(\x04\0\0\0\x14\0\0\0\x03\0\0\0GNU\0).{20}", re.S)
BANNER = re.compile(rb"Linux version [^\n\0]*")
PLAIN = (".config", "System.map", "Module.symvers", "modules.builtin", "modules.order")


def without_ids(data):
    return NOTE.sub(rb"\1" + bytes(20), data)


def sections(data):
    """Conteúdo das seções de um ELF de 64 bits, menos as de debug."""
    if data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("não é um ELF de 64 bits")
    offset, size, count, names = struct.unpack_from("<40xQ10xHHH", data)
    headers = [struct.unpack_from("<IIQQQQIIQQ", data, offset + i * size) for i in range(count)]
    table = headers[names][4]
    out = {}
    for h in headers:
        name = data[table + h[0] : data.index(b"\0", table + h[0])].decode()
        # As tabelas de nomes e símbolos citam as seções de debug pelo número.
        if h[1] in (2, 3) or re.match(r"\.(rela?)?\.?debug", name):
            continue
        body = b"" if h[1] == 8 else data[h[4] : h[4] + h[5]]
        out[name] = (h[1], h[5], h[2], without_ids(body))
    return out


def compare(a, b):
    """Devolve (explicadas, sem explicação) para duas pastas de saída."""
    known, bad = [], []
    images = [(d / "arch/arm64/boot/Image").read_bytes() for d in (a, b)]
    if images[0] != images[1]:
        ids = len(NOTE.findall(images[0]))
        if without_ids(images[0]) == without_ids(images[1]):
            known.append(f"Image: só os {ids} build IDs")
        else:
            banners = [BANNER.search(i) for i in images]
            same = banners[0] and banners[1] and banners[0].group() == banners[1].group()
            bad.append("Image: " + ("mesma versão, conteúdo diferente" if same else "versão, autor ou data diferentes no texto do kernel"))
    for name in (*PLAIN, *sorted(str(p.relative_to(a)) for p in (a / "arch/arm64/boot/dts").rglob("*.dtb"))):
        pair = [(d / name).read_bytes() if (d / name).is_file() else None for d in (a, b)]
        if pair[0] != pair[1]:
            bad.append(f"{name}: diferente ou só em um lado")
    mods = [{str(p.relative_to(d)) for p in d.rglob("*.ko")} for d in (a, b)]
    bad += [f"{m}: só em um lado" for m in sorted(mods[0] ^ mods[1])]
    ids = 0
    for m in sorted(mods[0] & mods[1]):
        x, y = (a / m).read_bytes(), (b / m).read_bytes()
        if x == y:
            continue
        x, y = sections(x), sections(y)
        if x == y:
            ids += 1
        else:
            bad.append(f"{m}: {', '.join(sorted(n for n in x.keys() | y.keys() if x.get(n) != y.get(n)))}")
    if ids:
        known.append(f"{ids} módulos: só build ID e debug")
    return known, bad, len(mods[0] & mods[1])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    args = ap.parse_args()
    try:
        known, bad, modules = compare(args.a, args.b)
    except (OSError, ValueError, struct.error) as e:
        print(f"ERRO  {e}")
        return 2
    for line in known:
        print(f"OK    {line}")
    for line in bad[:40]:
        print(f"FALHA {line}")
    print(f"{'REPROVADO' if bad else 'EQUIVALENTES'}: {modules} módulos em comum, {len(bad)} diferença(s) sem explicação")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
