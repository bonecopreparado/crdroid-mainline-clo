#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Resume uma saída do kernel do r8q e mostra o que muda de uma para outra.

    tools/kernel_report.py out/reference-0123            # tamanhos, versões, folga de boot
    tools/kernel_report.py out/bore-4567 --base out/reference-0123 --json bore.json

Com --base, compara configuração, símbolos exportados, módulos e tamanhos. Serve para dois candidatos e
para conferir o kernel avulso com o KERNEL_OBJ que a ROM gerou. Diferença aqui não reprova: quem exige
que duas builds sejam iguais é tools/compare_builds.py.

A folga de boot é o espaço entre o fim do kernel na memória e o DTB, que o cabeçalho v2 põe em
0x01f00000. Uma imagem que cabe na partição pode não caber nesse espaço. Sem folga, sai com código 1.
"""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_boot import DTB_ADDR, KERNEL_OFFSET  # noqa: E402
from kernel_config import parse_config  # noqa: E402

DTB = "arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb"
TOOLS = ("CC_VERSION_TEXT", "LD_VERSION", "LLD_VERSION", "RUSTC_VERSION_TEXT", "BINDGEN_VERSION_TEXT", "PAHOLE_VERSION")
SHOWN = (".text", ".rodata", ".init.text", ".data", ".bss", ".rela.dyn")


def sections(path):
    """{nome: tamanho} de um ELF de 64 bits, sem ler o arquivo todo: um vmlinux tem centenas de MB."""
    with open(path, "rb") as f:
        head = f.read(64)
        if head[:6] != b"\x7fELF\x02\x01":
            raise ValueError(f"{path} não é um ELF de 64 bits")
        offset, size, count, names = struct.unpack_from("<40xQ10xHHH", head)
        f.seek(offset)
        table = f.read(size * count)
        rows = [struct.unpack_from("<IIQQQQ", table, i * size) for i in range(count)]
        f.seek(rows[names][4])
        text = f.read(rows[names][5])
    return {text[r[0] : text.index(b"\0", r[0])].decode(): r[5] for r in rows if r[0]}


def symvers(path):
    """{símbolo: CRC}. Vazio quando o build não chegou aos módulos."""
    if not path.is_file():
        return {}
    return {row[1]: row[0] for row in (line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()) if len(row) >= 3}


def collect(out):
    image = (out / "arch/arm64/boot/Image").read_bytes()
    if image[56:60] != b"ARMd":
        raise ValueError(f"{out}: a Image não tem o cabeçalho do arm64")
    memory = struct.unpack_from("<Q", image, 16)[0]
    config, modules = parse_config(out / ".config"), sorted(out.rglob("*.ko"))
    release, log, dtb = out / "include/config/kernel.release", out / "build.log", out / DTB
    vmlinux = sections(out / "vmlinux") if (out / "vmlinux").is_file() else {}
    return {
        "release": release.read_text(encoding="utf-8").strip() if release.is_file() else "",
        "tools": {k: config[k].strip('"') for k in TOOLS if k in config},
        "image_bytes": len(image), "image_sha256": hashlib.sha256(image).hexdigest(), "memory_bytes": memory,
        "boot_room": DTB_ADDR - KERNEL_OFFSET - memory,
        "dtb_bytes": dtb.stat().st_size if dtb.is_file() else None,
        "dtb_sha256": hashlib.sha256(dtb.read_bytes()).hexdigest() if dtb.is_file() else None,
        "sections": {k: vmlinux[k] for k in SHOWN if k in vmlinux},
        "modules": len(modules), "module_names": [str(m.relative_to(out)) for m in modules],
        "warnings": len(re.findall(r"warning:", log.read_text(encoding="utf-8", errors="replace"))) if log.is_file() else None,
        "config": config, "symvers": symvers(out / "Module.symvers"),
    }  # fmt: skip


def delta(base, new):
    """O que mudou de base para new."""
    a, b = base["config"], new["config"]
    config = {k: [a.get(k, "n"), b.get(k, "n")] for k in sorted(a.keys() | b.keys()) if a.get(k, "n") != b.get(k, "n")}
    x, y = base["symvers"], new["symvers"]
    return {
        "config": config,
        "symbols": {"only_base": sorted(x.keys() - y.keys()), "only_new": sorted(y.keys() - x.keys()),
                    "crc_changed": sorted(k for k in x.keys() & y.keys() if x[k] != y[k]), "same": sum(x[k] == y[k] for k in x.keys() & y.keys())},
        "modules": {"only_base": sorted(set(base["module_names"]) - set(new["module_names"])), "only_new": sorted(set(new["module_names"]) - set(base["module_names"]))},
        "bytes": {k: [base[k], new[k]] for k in ("image_bytes", "memory_bytes", "boot_room")}
        | {f"seção {k}": [base["sections"].get(k, 0), new["sections"].get(k, 0)] for k in SHOWN if k in base["sections"] or k in new["sections"]},
        "release": [base["release"], new["release"]], "dtb_same": base["dtb_sha256"] == new["dtb_sha256"],
        "tools": {k: [base["tools"].get(k), new["tools"].get(k)] for k in TOOLS if base["tools"].get(k) != new["tools"].get(k)},
    }  # fmt: skip


def show(new, change, limit):
    out = [f"versão: {new['release'] or 'desconhecida'}", *(f"{k}: {v}" for k, v in new["tools"].items()),
           f"Image: {new['image_bytes']} bytes, {new['memory_bytes']} na memória, sha256 {new['image_sha256'][:16]}",
           f"folga de boot antes do DTB: {new['boot_room']} bytes",
           f"módulos: {new['modules']}, símbolos exportados: {len(new['symvers'])}, avisos do compilador: {'?' if new['warnings'] is None else new['warnings']}"]  # fmt: skip
    if change:
        out += ["", "Mudou em relação à base:"]
        for name, (a, b) in change["bytes"].items():
            out.append(f"  {name}: {a} → {b} ({b - a:+d}{f', {100 * (b - a) / a:+.2f}%' if a else ''})")
        for name, (a, b) in change["config"].items():
            out.append(f"  CONFIG_{name}: {a} → {b}")
        s, m = change["symbols"], change["modules"]
        out.append(f"  símbolos: {s['same']} com o mesmo CRC, {len(s['crc_changed'])} com outro, {len(s['only_base'])} saíram, {len(s['only_new'])} entraram")
        for label, names in (("outro CRC", s["crc_changed"]), ("saiu", s["only_base"] + m["only_base"]), ("entrou", s["only_new"] + m["only_new"])):
            out += [f"    {label}: {n}" for n in names[:limit]] + ([f"    e mais {len(names) - limit}"] if len(names) > limit else [])
        out.append(f"  DTB: {'igual' if change['dtb_same'] else 'diferente'}")
        out += [f"  {k}: {a} → {b}" for k, (a, b) in change["tools"].items()]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path, help="saída do Kbuild (O=)")
    ap.add_argument("--base", type=Path, help="outra saída, para comparar")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--limit", type=int, default=10, help="nomes mostrados em cada lista")
    args = ap.parse_args()
    try:
        new = collect(args.out)
        change = delta(collect(args.base), new) if args.base else None
    except (OSError, ValueError, struct.error) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2
    print("\n".join(show(new, change, args.limit)))
    if args.json:
        slim = {k: v for k, v in new.items() if k not in ("config", "symvers", "module_names")}
        args.json.write_text(json.dumps({"schema": 1, **slim, "delta": change}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if new["boot_room"] < 0:
        print("FALHA o kernel na memória passa por cima do DTB")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
