# SPDX-License-Identifier: Apache-2.0
"""Monta DTB, DTBO, cpio, LZ4 e boot.img mínimos. Nenhum deles inicia um aparelho."""
import hashlib
import struct

PAGE = 4096


def cells(*values):
    return struct.pack(f">{len(values)}I", *values)


def text(*values):
    return b"".join(v.encode() + b"\0" for v in values)


def fdt(tree):
    """`tree` é {propriedade: bytes, nó: dict}."""
    names, body = bytearray(), bytearray()

    def offset(name):
        raw = name.encode() + b"\0"
        at = names.find(raw)
        if at < 0:
            at = len(names)
            names.extend(raw)
        return at

    def emit(name, node):
        body.extend(cells(1) + name.encode() + b"\0")
        body.extend(b"\0" * (-len(body) % 4))
        for key, value in node.items():
            if not isinstance(value, dict):
                body.extend(cells(3, len(value), offset(key)) + value + b"\0" * (-len(value) % 4))
        for key, value in node.items():
            if isinstance(value, dict):
                emit(key, value)
        body.extend(cells(2))

    emit("", tree)
    body.extend(cells(9))
    start = 40 + 16
    total = start + len(body) + len(names)
    return cells(0xD00DFEED, total, start, start + len(body), 40, 17, 16, 0, len(names), len(body)) + b"\0" * 16 + bytes(body) + bytes(names)


def memory(start, end, **props):
    return {"reg": cells(0, start, 0, end - start), **props}


def dtb_tree():
    return {
        "reserved-memory": {
            "baixa": memory(0x80000000, 0x88400000, **{"no-map": b""}), "coprocessadores": memory(0x89200000, 0x90A00000, **{"no-map": b""}),
            "tela": memory(0x9C000000, 0x9E400000), "samsung": memory(0x9F000000, 0xB1C00000, **{"no-map": b""}),
        },
        "compatible": text("samsung,r8q", "qcom,sm8250"), "qcom,msm-id": cells(0x164, 0x20001), "qcom,board-id": cells(8, 0),
        "soc@0": {
            "compatible": text("simple-bus"), "phandle": cells(1),
            "spmi@c440000": {"pmic@0": {"pon@800": {"mode-bootloader": cells(2), "mode-recovery": cells(1)}}},
        },
        "__symbols__": {"soc": text("/soc@0")},
    }  # fmt: skip


def overlay_tree():
    return {
        "compatible": text("samsung,r8q", "qcom,sm8250"), "qcom,board-id": cells(8, 0), "dtbo-version": cells(0),
        "fragment@0": {"target": cells(0xFFFFFFFF), "__overlay__": {}}, "__fixups__": {"soc": text("/fragment@0:target:0")},
    }  # fmt: skip


def dtbo(*overlays, page=PAGE, size=PAGE):
    blobs = [fdt(o) for o in overlays]
    entries, data, pos = b"", b"", 32 + 32 * len(blobs)
    for b in blobs:
        entries += cells(len(b), pos, 0, 0, 0, 0, 0, 0)
        data += b
        pos += len(b)
    raw = cells(0xD7B7AB1E, pos, 32, 32, len(blobs), 32, page, 0) + entries + data
    return raw.ljust(size, b"\0")


def cpio(files):
    out = b""
    for n, (name, data) in enumerate([*files.items(), ("TRAILER!!!", b"")], 1):
        raw = name.encode() + b"\0"
        head = b"070701" + b"".join(b"%08X" % v for v in (n, 0o100644, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(raw), 0)) + raw
        out += head + b"\0" * (-len(head) % 4) + data + b"\0" * (-len(data) % 4)
    return out


def lz4(data):
    """LZ4 legado só com literais."""
    count, extra = len(data), b""
    token = min(count, 15) << 4
    if count >= 15:
        rest = count - 15
        extra = b"\xff" * (rest // 255) + bytes([rest % 255])
    block = bytes([token]) + extra + data
    return b"\x02\x21\x4c\x18" + struct.pack("<I", len(block)) + block


def kernel(release="7.4.0-teste", image_size=0x1B10000):
    head = struct.pack("<IIQQQQQQ4sI", 0, 0, 0, image_size, 0xA, 0, 0, 0, b"ARMd", 0)
    return head + f"Linux version {release} (teste)\0".encode() + b"\0" * 100


def module(release="7.4.0-teste"):
    return f"\0vermagic={release} SMP preempt mod_unload modversions aarch64\0".encode()


RAMDISK = {
    "init": b"x", "first_stage_ramdisk/fstab.r8q": b"x", "lib/modules/a.ko": module(), "lib/modules/b.ko": module(),
    "lib/modules/modules.dep": b"/lib/modules/a.ko: /lib/modules/b.ko\n/lib/modules/b.ko:\n",
}  # fmt: skip
CMDLINE = "androidboot.hardware=r8q androidboot.boot_devices=soc@0/1d84000.ufshc panic=30"


def boot(cmdline=CMDLINE, ramdisk=None, tree=None, image=None, version=2, page=PAGE, dtb_addr=0x1F00000, extra=b"", bad_id=False, overlay=b"", overlay_at=None):
    parts = [image or kernel(), lz4(cpio(RAMDISK if ramdisk is None else ramdisk)), b"", overlay, fdt(dtb_tree() if tree is None else tree)]
    digest = hashlib.sha1()
    for p in parts:
        digest.update(p + struct.pack("<I", len(p)))
    head = b"ANDROID!" + struct.pack("<10I", len(parts[0]), 0x8000, len(parts[1]), 0x1000000, 0, 0xF00000, 0x100, page, version, 0)
    head += b"\0" * 16 + cmdline.encode()[:512].ljust(512, b"\0") + (b"\1" * 20 if bad_id else digest.digest()).ljust(32, b"\0")
    if overlay_at is None:
        overlay_at = PAGE + sum(-(-len(p) // PAGE) * PAGE for p in parts[:3]) if overlay else 0
    head += extra.ljust(1024, b"\0") + struct.pack("<IQIIQ", len(overlay), overlay_at, 1660, len(parts[4]), dtb_addr)
    return b"".join(p + b"\0" * (-len(p) % PAGE) for p in [head, *parts])


LOGICAL = ["odm", "product", "system", "system_dlkm", "system_ext", "vendor", "vendor_dlkm"]


def super_empty(size=10292822016, group=10288627712, names=LOGICAL):
    """A mesma imagem que "lpmake --metadata-size 65536 --metadata-slots 2" grava para o r8q, sem conteúdo."""
    sealed = lambda head, at: head[:at] + hashlib.sha256(head).digest() + head[at + 32 :]  # noqa: E731
    name = lambda n: n.encode().ljust(36, b"\0")  # noqa: E731
    tables = [
        [name(n) + struct.pack("<IIII", 1, 0, 0, 1) for n in names], [],
        [name("default") + struct.pack("<IQ", 0, 0), name("qti_dynamic_partitions") + struct.pack("<IQ", 0, group)],
        [struct.pack("<QIIQ", 2048, 1 << 20, 0, size) + name("super") + struct.pack("<I", 0)],
    ]  # fmt: skip
    data, rows = b"", b""
    for table, entry in zip(tables, (52, 24, 48, 64)):
        rows += struct.pack("<III", len(data), len(table), entry)
        data += b"".join(table)
    header = struct.pack("<IHHI", 0x414C5030, 10, 0, 128) + bytes(32) + struct.pack("<I", len(data)) + hashlib.sha256(data).digest() + rows
    geometry = struct.pack("<II", 0x616C4467, 52) + bytes(32) + struct.pack("<III", 65536, 2, PAGE)
    return sealed(geometry, 8).ljust(PAGE, b"\0") + sealed(header, 12) + data
