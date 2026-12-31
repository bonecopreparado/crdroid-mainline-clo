#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confere as partições lógicas contra o orçamento do super e o formato combinado.

    tools/check_super.py --dir "$OUT"
    tools/check_super.py --image system=system.img --image vendor=vendor.img --partial
    tools/check_super.py --table super_empty.img

Aceita imagens cruas e esparsas. Não monta nada nem precisa de root. O limite é
o declarado nas árvores: a tabela física de cada variante ainda tem que ser
medida no aparelho antes de instalar.

--table lê a tabela lógica de um super_empty.img ou dos primeiros 256 KiB de uma
cópia do super e mostra grupos e partições. Não lê o conteúdo das partições.
"""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIB = 1 << 20
SPARSE = 0xED26FF3A
EROFS_MAGIC, EXT4_MAGIC = 0xE0F5E1E2, 0xEF53
# O mesmo bit cobre dedupe e fragments. O kernel dos recoveries atuais não monta nenhum dos dois.
EROFS_DEDUPE = 0x20
FORMAT = {"system": "ext4", "product": "ext4", "system_ext": "ext4",
          "vendor": "erofs", "odm": "erofs", "system_dlkm": "erofs", "vendor_dlkm": "erofs"}  # fmt: skip


class ImageError(ValueError):
    pass


class Reader:
    """Lê uma imagem crua ou esparsa pelo deslocamento já expandido."""

    def __init__(self, path):
        self.f = open(path, "rb")
        head = self.f.read(28)
        self.chunks = None
        if len(head) == 28 and struct.unpack_from("<I", head)[0] == SPARSE:
            _, major, _, file_hdr, chunk_hdr, block, blocks, chunks, _ = struct.unpack("<IHHHHIIII", head)
            if major != 1 or file_hdr < 28 or chunk_hdr < 12 or not block or block % 4:
                raise ImageError("cabeçalho esparso inválido")
            self.size, self.chunks, pos, out = block * blocks, [], file_hdr, 0
            end = self.f.seek(0, 2)
            for _ in range(chunks):
                self.f.seek(pos)
                raw = self.f.read(12)
                if len(raw) < 12:
                    raise ImageError("imagem esparsa cortada")
                kind, _, count, total = struct.unpack("<HHII", raw)
                if pos + total > end or total < chunk_hdr or (kind == 0xCAC1 and total != chunk_hdr + count * block):
                    raise ImageError("bloco esparso fora do arquivo")
                self.chunks.append((out, out + count * block, kind, pos + chunk_hdr))
                out += count * block if kind != 0xCAC4 else 0
                pos += total
            if out != self.size:
                raise ImageError(f"os blocos somam {out} bytes, o cabeçalho diz {self.size}")
        else:
            self.size = self.f.seek(0, 2)

    def read(self, offset, length):
        if self.chunks is None:
            self.f.seek(offset)
            return self.f.read(length)
        for start, end, kind, pos in self.chunks:
            if start <= offset and offset + length <= end:
                if kind == 0xCAC1:
                    self.f.seek(pos + offset - start)
                    return self.f.read(length)
                self.f.seek(pos)
                return (self.f.read(4) * (length // 4 + 1))[:length] if kind == 0xCAC2 else b"\0" * length
        return b"\0" * length


def filesystem(reader):
    """Devolve (tipo, observação, tamanho que o sistema de arquivos declara)."""
    sb = reader.read(1024, 128)
    if len(sb) < 128:
        raise ImageError("menor que um superbloco")
    if struct.unpack_from("<I", sb)[0] == EROFS_MAGIC:
        flags = struct.unpack_from("<I", sb, 80)[0]
        return "erofs", "usa dedupe ou fragments" if flags & EROFS_DEDUPE else "", struct.unpack_from("<I", sb, 36)[0] << sb[12]
    if struct.unpack_from("<H", sb, 56)[0] == EXT4_MAGIC:
        blocks, log = struct.unpack_from("<I", sb, 4)[0], struct.unpack_from("<I", sb, 24)[0]
        return "ext4", "", blocks << (10 + log)
    return "desconhecido", "", 0


def lp_table(data):
    """Tabela lógica do liblp: tamanho do super, grupos e partições em bytes.

    A imagem do lpmake começa na geometria. No aparelho há 4096 bytes livres antes
    e uma segunda cópia da geometria depois.
    """
    sha = lambda raw: hashlib.sha256(raw).digest()  # noqa: E731
    start = 0 if data[:4] == b"gDla" else 4096
    if data[start : start + 4] != b"gDla":
        raise ImageError("não há tabela lógica no começo do arquivo")
    size = struct.unpack_from("<I", data, start + 4)[0]
    geometry = data[start : start + size]
    if sha(geometry[:8] + bytes(32) + geometry[40:]) != geometry[8:40]:
        raise ImageError("a geometria não confere com o próprio hash")
    at = start + (4096 if start == 0 else 8192)
    magic, major, minor, size = struct.unpack_from("<IHHI", data, at)
    header = data[at : at + size]
    if magic != 0x414C5030 or major != 10 or sha(header[:12] + bytes(32) + header[44:]) != header[12:44]:
        raise ImageError("cabeçalho da tabela lógica inválido")
    length, digest = struct.unpack_from("<I32s", header, 44)
    tables = data[at + size : at + size + length]
    if len(tables) != length or sha(tables) != digest:
        raise ImageError("a tabela lógica não confere com o próprio hash")
    rows = []
    for n, form in enumerate(("<36sIIII", "<QIQI", "<36sIQ", "<QIIQ36sI")):
        offset, count, entry = struct.unpack_from("<III", header, 80 + 12 * n)
        rows.append([struct.unpack_from(form, tables, offset + i * entry) for i in range(count)])
    partitions, extents, groups, devices = rows
    name = lambda raw: raw.rstrip(b"\0").decode()  # noqa: E731
    return {
        "version": f"{major}.{minor}",
        "devices": {name(d[4]): d[3] for d in devices},
        "groups": {name(g[0]): g[2] for g in groups},
        "partitions": {name(p[0]): (name(groups[p[4]][0]), 512 * sum(e[0] for e in extents[p[2] : p[2] + p[3]])) for p in partitions},
    }


def table_problems(table, limits):
    """O que na tabela diverge do que as árvores declaram para o r8q."""
    out = []
    if table["devices"] != {"super": limits["super"]}:
        out.append(f"super de {table['devices']}, declarado {limits['super']}")
    groups = {k: v for k, v in table["groups"].items() if k != "default"}
    if list(groups.values()) != [limits["group"]]:
        out.append(f"grupos {groups}, esperado um de {limits['group']}")
    if set(table["partitions"]) != set(limits["logical"]):
        out.append(f"partições {', '.join(sorted(table['partitions']))}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", type=Path, help="diretório com <partição>.img")
    ap.add_argument("--image", action="append", default=[], metavar="NOME=ARQUIVO")
    ap.add_argument("--partial", action="store_true", help="não exige as sete partições")
    ap.add_argument("--table", type=Path, help="só lê a tabela lógica deste arquivo")
    ap.add_argument("--sources", type=Path, default=ROOT / "research" / "r8q-sources.json")
    args = ap.parse_args()
    limits = json.loads(args.sources.read_text(encoding="utf-8"))["partitions"]
    if args.table:
        try:
            with open(args.table, "rb") as f:
                table = lp_table(f.read(256 << 10))
        except (OSError, ImageError, struct.error, IndexError, UnicodeDecodeError) as e:
            print(f"FALHA {args.table}: {e}")
            return 1
        print(f"versão {table['version']}, dispositivos {table['devices']}")
        for name, size in table["groups"].items():
            print(f"grupo {name}: limite {size} bytes")
        for name, (group, size) in table["partitions"].items():
            print(f"partição {name}: {size} bytes em {group}")
        problems = table_problems(table, limits)
        for text in problems:
            print(f"FALHA {text}")
        return 1 if problems else 0
    images = {n: args.dir / f"{n}.img" for n in limits["logical"] if args.dir and (args.dir / f"{n}.img").exists()}
    for item in args.image:
        name, sep, path = item.partition("=")
        if not sep or name not in limits["logical"]:
            ap.error(f"--image {item}: use NOME=ARQUIVO, com NOME em {', '.join(limits['logical'])}")
        images[name] = Path(path)
    if not images:
        ap.error("nenhuma imagem encontrada")
    failed = used = padded = 0

    def fail(text):
        nonlocal failed
        failed += 1
        print(f"FALHA {text}")

    if limits["group"] + 4 * MIB > limits["super"]:
        fail("o grupo não deixa 4 MiB para os metadados do super")
    missing = [n for n in limits["logical"] if n not in images]
    if missing and not args.partial:
        fail(f"faltam imagens: {', '.join(missing)}")
    for name, path in images.items():
        try:
            reader = Reader(path)
            kind, note, declared = filesystem(reader)
        except (OSError, ImageError, struct.error) as e:
            fail(f"{name}: {e}")
            continue
        used += reader.size
        padded += (reader.size + MIB - 1) // MIB * MIB
        text = f"{name}: {reader.size / MIB:.1f} MiB, {kind}"
        if kind != FORMAT[name]:
            fail(f"{text}, esperado {FORMAT[name]}")
        elif note:
            fail(f"{text}, {note}")
        elif reader.size % 4096:
            fail(f"{text}, tamanho não é múltiplo de 4096")
        elif declared > reader.size:
            fail(f"{text}, mas o sistema de arquivos declara {declared} bytes: imagem cortada")
        else:
            print(f"OK    {text}")
    text = f"soma {used} bytes, {padded} alinhada a 1 MiB, limite do grupo {limits['group']}"
    if padded > limits["group"]:
        fail(f"{text}: passa {padded - limits['group']} bytes")
    else:
        print(f"OK    {text}: sobram {(limits['group'] - padded) / MIB:.0f} MiB")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
