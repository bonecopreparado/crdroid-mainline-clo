#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confere boot.img, recovery.img e dtbo.img contra o que o bootloader Samsung lê.

    tools/check_boot.py --dtbo "$OUT/dtbo.img" --boot "$OUT/boot.img" \\
        --recovery "$OUT/recovery.img" --load modules.load.basic

Uma aprovação prova só a estrutura: cabeçalho, tamanhos, cmdline, DTB, overlay e
conteúdo do ramdisk. Não prova que o aparelho inicia. Com o fdtoverlay instalado
o overlay também é aplicado de verdade no DTB.
"""
import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fdt  # noqa: E402

PAGE = 4096
CMDLINE_LIMIT = 512
DTB_ADDR = 0x01F00000
KERNEL_OFFSET = 0x8000
FIRST = {"androidboot.hardware": "r8q", "androidboot.boot_devices": "soc@0/1d84000.ufshc"}
# O que o firmware da Samsung usa, segundo kona.dtsi, kona-sec-memory-common.dtsi e
# kona-sec-r8q-r00.dtsi do kernel dela (9ac73d6d2540). Se o Linux mapear uma faixa
# dessas, uma leitura especulativa pode reiniciar o aparelho sem deixar log.
FIRMWARE_MEMORY = (
    (0x80000000, 0x80600000, "hipervisor"), (0x80603000, 0x80894000, "XBL, AOP e cmd-db"), (0x80900000, 0x80B00000, "SMEM"),
    (0x80B00000, 0x88400000, "TrustZone"), (0x89200000, 0x9031C000, "coprocessadores"), (0x90400000, 0x90A00000, "CDSP seguro"),
    (0x9F000000, 0x9FA00000, "depuração da Samsung"), (0x9FA00000, 0x9FB00000, "ramoops"), (0xA0001000, 0xA0002000, "KASLR"),
    (0xB0100000, 0xB0200000, "TIMA"),
)  # fmt: skip
SPLASH = (0x9C000000, 0x9E400000, "imagem do bootloader na tela")
LAB_ONLY = re.compile(
    r"^(androidboot\.selinux=permissive|enforcing=0|androidboot\.console=.*|androidboot\.apex\.early_adbd=.*|"
    r"androidboot\.init_fatal_panic=.*|init_on_alloc=0|kasan=.*|nokaslr|module\.sig_enforce=0)$"
)


class Report:
    def __init__(self):
        self.failed = self.warned = 0

    def ok(self, text):
        print(f"OK    {text}")

    def warn(self, text):
        self.warned += 1
        print(f"AVISO {text}")

    def fail(self, text):
        self.failed += 1
        print(f"FALHA {text}")

    def check(self, good, text, detail=""):
        self.ok(text) if good else self.fail(f"{text}{': ' + detail if detail else ''}")
        return good


def pages(size):
    return (size + PAGE - 1) // PAGE * PAGE


def boot_parts(raw):
    """Devolve cabeçalho e partes de uma imagem v2, ou lança ValueError."""
    if len(raw) < 1660 or raw[:8] != b"ANDROID!":
        raise ValueError("não é uma imagem de boot Android")
    keys = ("kernel_size", "kernel_addr", "ramdisk_size", "ramdisk_addr", "second_size", "second_addr", "tags_addr",
            "page_size", "header_version", "os_version")  # fmt: skip
    h = dict(zip(keys, struct.unpack_from("<10I", raw, 8)))
    if h["header_version"] != 2:
        raise ValueError(f"header v{h['header_version']}, esperado v2")
    if h["page_size"] != PAGE:
        raise ValueError(f"página de {h['page_size']} bytes, esperado {PAGE}")
    h["cmdline"], h["id"], h["extra_cmdline"] = raw[64:576], raw[576:608], raw[608:1632]
    h["recovery_dtbo_size"], h["recovery_dtbo_offset"], h["header_size"], h["dtb_size"], h["dtb_addr"] = struct.unpack_from("<IQIIQ", raw, 1632)
    parts, pos = {}, PAGE
    for name in ("kernel", "ramdisk", "second", "recovery_dtbo", "dtb"):
        size = h[f"{name}_size"]
        if pos + size > len(raw):
            raise ValueError(f"{name} passa do fim do arquivo")
        if name == "recovery_dtbo" and size and h["recovery_dtbo_offset"] != pos:
            raise ValueError(f"o cabeçalho põe o overlay em {h['recovery_dtbo_offset']:#x}, e ele está em {pos:#x}")
        parts[name] = raw[pos : pos + size]
        pos += pages(size)
    return h, parts, pos


def overlays(raw):
    """Quantos overlays a tabela declara; 0 se não é uma tabela."""
    magic, _, _, _, count = struct.unpack_from(">5I", raw.ljust(20, b"\0"))
    return count if magic == 0xD7B7AB1E else 0


def missing_memory(root):
    """Faixas do firmware que /reserved-memory deixa de fora."""
    ranges, unmapped = [], []
    for node in getattr(root.child("reserved-memory"), "children", ()):
        if node.strings("status") not in ([], ["okay"], ["ok"]):
            continue
        reg = node.u32("reg")
        for a, b, c, d in zip(*(reg[i::4] for i in range(4))):
            start = a << 32 | b
            ranges.append((start, start + (c << 32 | d)))
            if "no-map" in node.props:
                unmapped.append(ranges[-1])

    def covered(start, end, known):
        for first, last in sorted(known):
            if first <= start < last:
                start = last
        return start >= end

    lost = [r for r in FIRMWARE_MEMORY if not covered(r[0], r[1], unmapped)] + ([] if covered(*SPLASH[:2], ranges) else [SPLASH])
    return ", ".join(f"{name} em {start:#x}" for start, _, name in lost)


def check_dtb(rep, where, data):
    try:
        root = fdt.parse(data)
    except fdt.FdtError as e:
        rep.fail(f"{where}: DTB inválido: {e}")
        return
    rep.check("samsung,r8q" in root.strings("compatible"), f"{where}: DTB do samsung,r8q", str(root.strings("compatible")))
    symbols = root.child("__symbols__")
    rep.check(symbols is not None and symbols.strings("soc") == ["/soc@0"], f"{where}: __symbols__ com soc", "compile o DTB com -@")
    msm, board = root.u32("qcom,msm-id"), root.u32("qcom,board-id")
    rep.check(msm[:1] == [0x164], f"{where}: qcom,msm-id do SM8250 ({' '.join(map(hex, msm))})")
    rep.check(len(board) == 2, f"{where}: qcom,board-id presente ({' '.join(map(str, board))})")
    pon = root.find("/soc@0/spmi@c440000/pmic@0/pon@800")
    rep.check(pon is not None and pon.u32("mode-recovery") == [1], f"{where}: DTB diz como pedir o recovery ao bootloader", "um erro fatal do init vira reinício sem fim")
    lost = missing_memory(root)
    rep.check(not lost, f"{where}: memória do firmware reservada no DTB", lost)


def unlz4(data):
    """Descompacta o formato LZ4 legado, o único que o kernel aceita em ramdisk."""
    out, pos = bytearray(), 4
    try:
        while pos + 4 <= len(data):
            size = int.from_bytes(data[pos : pos + 4], "little")
            pos += 4
            if size == 0x184C2102:
                continue
            end = pos + size
            if not size or end > len(data):
                if not any(data[pos - 4 :]):
                    break
                raise ValueError("bloco LZ4 passa do fim")
            start = len(out)
            while pos < end:
                token = data[pos]
                pos += 1
                count = token >> 4
                if count == 15:
                    while True:
                        count += data[pos]
                        pos += 1
                        if data[pos - 1] != 255:
                            break
                out += data[pos : pos + count]
                pos += count
                if pos >= end:
                    break
                back = data[pos] | data[pos + 1] << 8
                pos += 2
                count = token & 15
                if count == 15:
                    while True:
                        count += data[pos]
                        pos += 1
                        if data[pos - 1] != 255:
                            break
                count += 4
                at = len(out) - back
                if not back or at < start:
                    raise ValueError("referência LZ4 inválida")
                while count > 0:
                    piece = out[at : at + count]
                    out += piece
                    count -= len(piece)
            if pos != end:
                raise ValueError("bloco LZ4 desalinhado")
    except IndexError as e:
        raise ValueError("bloco LZ4 cortado") from e
    return bytes(out)


def cpio_names(data):
    out, pos = {}, 0
    while data[pos : pos + 6] == b"070701":
        field = [int(data[pos + 6 + 8 * i : pos + 14 + 8 * i], 16) for i in range(13)]
        name = data[pos + 110 : pos + 110 + field[11] - 1].decode("utf-8", "replace")
        start = pos + 110 + field[11]
        start += -start % 4
        if name == "TRAILER!!!":
            pos = start
            while data[pos : pos + 1] == b"\0":
                pos += 1
            continue
        out[name.lstrip("./")] = (field[1], data[start : start + field[6]])
        pos = start + field[6]
        pos += -pos % 4
    return out


def check_ramdisk(rep, where, data, wanted, release):
    if not rep.check(data[:4] == b"\x02\x21\x4c\x18", f"{where}: ramdisk LZ4 legado", data[:4].hex()):
        return
    try:
        names = cpio_names(unlz4(data))
    except ValueError as e:
        rep.fail(f"{where}: ramdisk não descompacta: {e}")
        return
    rep.check("init" in names, f"{where}: init no ramdisk")
    rep.check(any(re.search(r"(^|/)(fstab\.r8q|recovery\.fstab)$", n) for n in names), f"{where}: fstab no ramdisk")
    modules = {n.rsplit("/", 1)[-1]: v[1] for n, v in names.items() if n.endswith(".ko")}
    if wanted:
        missing = [m for m in wanted if m not in modules]
        rep.check(not missing, f"{where}: {len(wanted)} módulos da lista no ramdisk", "faltam " + " ".join(missing))
        dep = next((v[1].decode() for n, v in names.items() if n.endswith("lib/modules/modules.dep")), "")
        need = {Path(d).name for line in dep.splitlines() if Path(line.split(":")[0]).name in modules for d in line.partition(":")[2].split()}
        rep.check(bool(dep) and need <= set(modules), f"{where}: dependências dos módulos no ramdisk", "faltam " + (" ".join(sorted(need - set(modules))) or "modules.dep"))
    if modules and release:
        other = sorted(n for n, m in modules.items() if b"vermagic=" + release.encode() + b" " not in m)
        rep.check(not other, f"{where}: módulos do mesmo kernel ({release})", " ".join(other))


def check_image(rep, where, path, limit, wanted, lab):
    try:
        raw = path.read_bytes()
        h, parts, end = boot_parts(raw)
    except (OSError, ValueError) as e:
        rep.fail(f"{where}: {e}")
        return None
    rep.ok(f"{where}: header v2, páginas de {PAGE} bytes")
    rep.check(len(raw) <= limit, f"{where}: {len(raw)} bytes cabem na partição de {limit}", f"sobram {limit - len(raw)}")
    rep.check(end <= len(raw) or end - len(raw) < PAGE, f"{where}: partes dentro do arquivo")
    rep.check(h["header_size"] == 1660, f"{where}: tamanho do cabeçalho", str(h["header_size"]))

    digest = hashlib.sha1()
    for name in ("kernel", "ramdisk", "second", "recovery_dtbo", "dtb"):
        digest.update(parts[name] + struct.pack("<I", len(parts[name])))
    rep.check(h["id"][:20] == digest.digest(), f"{where}: SHA-1 das partes confere com o cabeçalho")

    kernel = parts["kernel"]
    if rep.check(kernel[56:60] == b"ARMd", f"{where}: kernel é um Image sem compressão", kernel[:4].hex()):
        size = struct.unpack_from("<Q", kernel, 16)[0]
        room = DTB_ADDR - KERNEL_OFFSET - size
        rep.check(room >= 0, f"{where}: kernel na memória termina antes do DTB, folga de {room} bytes", f"image_size {size:#x}")
    rep.check(h["dtb_addr"] == DTB_ADDR, f"{where}: DTB em {DTB_ADDR:#x}", hex(h["dtb_addr"]))
    if rep.check(h["dtb_size"] > 0, f"{where}: DTB embutido"):
        check_dtb(rep, where, parts["dtb"])

    cmdline = h["cmdline"].rstrip(b"\0")
    rep.check(len(cmdline) < CMDLINE_LIMIT, f"{where}: cmdline de {len(cmdline)} bytes, limite {CMDLINE_LIMIT - 1}")
    rep.check(not h["extra_cmdline"].strip(b"\0"), f"{where}: extra_cmdline vazio", "o bootloader ignora esse campo")
    words = cmdline.decode("ascii", "replace").split()
    for key, value in FIRST.items():
        found = [w.partition("=")[2] for w in words if w.partition("=")[0] == key]
        rep.check(found[:1] == [value], f"{where}: {key}={value}", str(found or "ausente"))
    special = [w for w in words if LAB_ONLY.match(w)]
    if lab and special:
        rep.warn(f"{where}: parâmetros de laboratório: {' '.join(special)}")
    else:
        rep.check(not special, f"{where}: sem parâmetros de laboratório", " ".join(special))

    release = re.search(rb"Linux version (\S+)", kernel)
    check_ramdisk(rep, where, parts["ramdisk"], wanted, release.group(1).decode() if release else "")
    return parts


def check_dtbo(rep, where, raw, limits, base):
    if not raw.strip(b"\0"):
        rep.fail(f"{where}: o arquivo está zerado, o bootloader exige um overlay real")
        return
    rep.check(len(raw) <= min(limits), f"{where}: {len(raw)} bytes cabem nas duas tabelas declaradas ({' e '.join(map(str, limits))})")
    if len(raw) < 32:
        rep.fail(f"{where}: menor que o cabeçalho")
        return
    magic, total, header, entry, count, offset, page, version = struct.unpack(">8I", raw[:32])
    if not rep.check(magic == 0xD7B7AB1E, f"{where}: assinatura da tabela", f"{magic:#010x}"):
        return
    good = header == 32 and entry == 32 and offset >= 32 and total <= len(raw) and offset + count * entry <= total
    if not rep.check(good and count > 0, f"{where}: tabela v{version} com {count} overlay(s), página {page}"):
        return
    match = 0
    for i in range(count):
        size, start = struct.unpack_from(">2I", raw, offset + i * entry)
        blob = raw[start : start + size]
        try:
            if start + size > total:
                raise fdt.FdtError("fora da tabela")
            root = fdt.parse(blob)
        except fdt.FdtError as e:
            rep.fail(f"{where}: overlay {i}: {e}")
            continue
        fixups = root.child("__fixups__")
        targets = {k for k in (fixups.props if fixups else {})}
        fine = root.u32("qcom,board-id") == [8, 0] and root.u32("dtbo-version") == [0] and "soc" in targets
        match += fine
        rep.check(fine, f"{where}: overlay {i} com board-id <8 0>, dtbo-version <0> e alvo &soc",
                  f"board-id {root.u32('qcom,board-id')}, dtbo-version {root.u32('dtbo-version')}, alvos {sorted(targets)}")
        if not base:
            continue
        try:
            tree = fdt.parse(base)
        except fdt.FdtError:
            continue
        symbols, missing = tree.child("__symbols__"), []
        for name in sorted(targets):
            path = (symbols.strings(name) if symbols else []) or [""]
            node = tree.find(path[0]) if path[0] else None
            if node is None or not node.u32("phandle"):
                missing.append(name)
        rep.check(not missing, f"{where}: overlay {i} só usa símbolos que existem no DTB, com phandle", " ".join(missing))
        if missing or not shutil.which("fdtoverlay"):
            continue
        with tempfile.TemporaryDirectory(prefix="r8q-dtbo-") as d:
            (Path(d) / "base.dtb").write_bytes(base)
            (Path(d) / "o.dtbo").write_bytes(blob)
            r = subprocess.run(["fdtoverlay", "-i", f"{d}/base.dtb", "-o", f"{d}/out.dtb", f"{d}/o.dtbo"],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
            rep.check(r.returncode == 0, f"{where}: overlay {i} aplica no DTB", r.stdout.decode(errors="replace").strip()[:200])
    if not match:
        rep.fail(f"{where}: nenhum overlay serve ao r8q")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--boot", type=Path)
    ap.add_argument("--recovery", type=Path)
    ap.add_argument("--dtbo", type=Path)
    ap.add_argument("--load", type=Path, action="append", default=[], help="lista de módulos que tem que estar no ramdisk")
    ap.add_argument("--lab", action="store_true", help="aceita parâmetros da variante de laboratório")
    ap.add_argument("--sources", type=Path, default=ROOT / "research" / "r8q-sources.json")
    args = ap.parse_args()
    if not (args.boot or args.recovery or args.dtbo):
        ap.error("informe ao menos uma imagem")
    limits = json.loads(args.sources.read_text(encoding="utf-8"))["partitions"]
    wanted = [w for f in args.load for w in f.read_text().split()]
    tables = [limits["dtbo"], limits["dtbo_downstream"]]
    rep, base = Report(), b""
    for where in ("boot", "recovery"):
        path = getattr(args, where)
        if path:
            parts = check_image(rep, where, path, limits[where], wanted, args.lab)
            if not parts:
                continue
            base = base or parts["dtb"]
            own = parts["recovery_dtbo"]
            if where == "recovery" and rep.check(own, "recovery: leva o próprio overlay", "sem ele, o recovery para quando o dtbo original volta"):
                check_dtbo(rep, "recovery", own, tables, parts["dtb"])
    if args.dtbo:
        try:
            check_dtbo(rep, "dtbo", args.dtbo.read_bytes(), tables, base)
        except OSError as e:
            rep.fail(f"dtbo: {e}")
    print(f"\n{rep.failed} falha(s), {rep.warned} aviso(s). Aprovação estática não prova boot no aparelho.")
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
