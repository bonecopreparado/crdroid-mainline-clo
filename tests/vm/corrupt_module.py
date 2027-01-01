#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Gera variantes de um .ko com metadados incompatíveis.

  vermagic  troca as opções de compilação declaradas (preempt -> preemp_)
  crc       inverte o CRC de um símbolo importado
  sem-crc   apaga a tabela de versões de símbolos

O código do módulo não muda. As saídas só servem para a VM de teste.
"""

import argparse
import pathlib
import struct


def sections(data):
    if data[:6] != b"\x7fELF\x02\x01":
        raise SystemExit("não é um ELF de 64 bits little-endian")
    shoff = struct.unpack_from("<Q", data, 0x28)[0]
    entsize, count, strndx = struct.unpack_from("<HHH", data, 0x3A)
    raw = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * entsize) for i in range(count)]
    names = raw[strndx]
    out = {}
    for i, s in enumerate(raw):
        start = names[4] + s[0]
        name = data[start : data.index(b"\0", start)].decode()
        out[name] = {"offset": s[4], "size": s[5], "header": shoff + i * entsize}
    return out


def vermagic(data, secs):
    s = secs[".modinfo"]
    info = data[s["offset"] : s["offset"] + s["size"]]
    at = info.index(b"vermagic=")
    end = info.index(b"\0", at)
    old = info[at:end]
    if b" preempt" not in old:
        raise SystemExit(f"vermagic inesperado: {old!r}")
    new = old.replace(b" preempt", b" preemp_", 1)
    data[s["offset"] + at : s["offset"] + end] = new


def crc(data, secs):
    """Inverte o primeiro CRC de cada tabela que existir."""
    done = False
    for name in ("__versions", "__version_ext_crcs"):
        s = secs.get(name)
        if s and s["size"]:
            value = struct.unpack_from("<I", data, s["offset"])[0]
            struct.pack_into("<I", data, s["offset"], value ^ 0xFFFFFFFF)
            done = True
    if not done:
        raise SystemExit("o módulo não tem CRCs: o kernel foi compilado sem MODVERSIONS?")


def no_crc(data, secs):
    """Renomeia as tabelas. O carregador as procura pelo nome."""
    done = False
    for name in ("__versions", "__version_ext_crcs", "__version_ext_names"):
        if name in secs:
            strndx = struct.unpack_from("<H", data, 0x3E)[0]
            shoff = struct.unpack_from("<Q", data, 0x28)[0]
            names = struct.unpack_from("<IIQQQQIIQQ", data, shoff + strndx * 64)
            start = names[4] + struct.unpack_from("<I", data, secs[name]["header"])[0]
            data[start : start + 2] = b"xx"
            done = True
    if not done:
        raise SystemExit("o módulo não tem tabela de versões")


VARIANTS = {"vermagic": vermagic, "crc": crc, "sem-crc": no_crc}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("module", type=pathlib.Path)
    ap.add_argument("variant", choices=sorted(VARIANTS))
    ap.add_argument("output", type=pathlib.Path)
    args = ap.parse_args()
    data = bytearray(args.module.read_bytes())
    VARIANTS[args.variant](data, sections(data))
    args.output.write_bytes(data)


if __name__ == "__main__":
    main()
