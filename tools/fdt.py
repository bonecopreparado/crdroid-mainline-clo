# SPDX-License-Identifier: Apache-2.0
"""Leitor mínimo de FDT (DTB e DTBO), sem dependências."""
import struct

MAGIC = 0xD00DFEED


class FdtError(ValueError):
    pass


class Node:
    __slots__ = ("name", "parent", "props", "children")

    def __init__(self, name, parent=None):
        self.name, self.parent, self.props, self.children = name, parent, {}, []

    @property
    def path(self):
        return "/" if self.parent is None else self.parent.path.rstrip("/") + "/" + self.name

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def child(self, name):
        return next((c for c in self.children if c.name == name), None)

    def find(self, path):
        node = self
        for part in filter(None, path.split("/")):
            node = node and node.child(part)
        return node

    def strings(self, prop):
        raw = self.props.get(prop, b"")
        return [s.decode("ascii", "replace") for s in raw.split(b"\0") if s]

    def u32(self, prop):
        raw = self.props.get(prop, b"")
        return list(struct.unpack(f">{len(raw) // 4}I", raw[: len(raw) // 4 * 4]))


def _cstr(data, off, end):
    stop = data.find(b"\0", off, end)
    if stop < 0:
        raise FdtError("texto sem fim")
    return data[off:stop].decode("ascii", "replace"), stop + 1


def parse(data):
    """Devolve o nó raiz. Recusa cabeçalho incoerente em vez de adivinhar."""
    if len(data) < 40:
        raise FdtError("arquivo menor que o cabeçalho")
    magic, total, off_struct, off_strings, _, version, last, _, size_strings, size_struct = struct.unpack(">10I", data[:40])
    if magic != MAGIC:
        raise FdtError(f"assinatura {magic:#010x}")
    if total > len(data) or total < 40:
        raise FdtError(f"totalsize {total}, arquivo {len(data)}")
    if version < 17 or last > 17:
        raise FdtError(f"versão {version}")
    if off_struct + size_struct > total or off_strings + size_strings > total:
        raise FdtError("bloco fora do arquivo")
    pos, end, node, root = off_struct, off_struct + size_struct, None, None
    while pos + 4 <= end:
        (token,) = struct.unpack_from(">I", data, pos)
        pos += 4
        if token == 1:
            name, pos = _cstr(data, pos, end)
            pos += -pos % 4
            new = Node(name, node)
            if node is not None:
                node.children.append(new)
            elif root is not None:
                raise FdtError("duas raízes")
            else:
                root = new
            node = new
        elif token == 2:
            if node is None:
                raise FdtError("fim de nó sem início")
            node = node.parent
        elif token == 3:
            if node is None or pos + 8 > end:
                raise FdtError("propriedade fora de nó")
            size, name_off = struct.unpack_from(">2I", data, pos)
            pos += 8
            if pos + size > end or name_off >= size_strings:
                raise FdtError("propriedade fora do bloco")
            node.props[_cstr(data, off_strings + name_off, off_strings + size_strings)[0]] = data[pos : pos + size]
            pos += size + (-size % 4)
        elif token == 9:
            if node is not None or root is None:
                raise FdtError("árvore incompleta")
            return root
        elif token != 4:
            raise FdtError(f"token {token:#x}")
    raise FdtError("estrutura sem fim")


def phandles(root):
    out = {}
    for node in root.walk():
        value = node.u32("phandle") or node.u32("linux,phandle")
        if value:
            out[value[0]] = node
    return out
