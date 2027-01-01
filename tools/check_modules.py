#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confere se o primeiro estágio consegue chegar ao armazenamento.

    tools/check_modules.py --modules lib/modules/7.4.0-r8q-crdroid+ --image Image \\
        --dtb sm8250-samsung-r8q.dtb --options modules.options \\
        --load modules.load.basic --load modules.load.drm --load modules.load.touchscreen \\
        --extra qcom-wdt.ko

Parte do UFS no DTB e segue relógios, reguladores, PHY, IOMMU, energia e
interconexão até o fim. Cada fornecedor precisa de um driver embutido no Image
ou de um módulo na lista do primeiro estágio. Também confere dependências,
vermagic e se cada opção de módulo existe. É análise estática: não prova que o
hardware responde.
"""
import argparse
import fnmatch
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fdt  # noqa: E402

# Propriedades que o fw_devlink trata como fornecedor, com a célula de cada uma.
CELLS = {
    "clocks": "#clock-cells", "assigned-clocks": "#clock-cells", "resets": "#reset-cells", "phys": "#phy-cells",
    "power-domains": "#power-domain-cells", "interconnects": "#interconnect-cells", "iommus": "#iommu-cells",
    "interrupts-extended": "#interrupt-cells", "dmas": "#dma-cells", "mboxes": "#mbox-cells",
    "memory-region": None, "interrupt-parent": None, "qcom,bcm-voters": None, "nvmem-cells": None, "qcom,ice": None,
}  # fmt: skip
# Tratados pelo núcleo antes de existir driver de dispositivo.
CORE = {"arm,psci-1.0", "arm,gic-v3", "fixed-clock", "simple-bus", "shared-dma-pool", "syscon"}
FILESYSTEMS = ("dm_mod", "dm_verity", "erofs", "ext4", "f2fs")


def modinfo(data, key):
    return [m.decode("ascii", "replace") for m in re.findall(rb"(?:^|\0)" + key.encode() + rb"=([^\0]*)", data)]


def suppliers(node, by_phandle):
    """Nós que `node` cita. Ignora o que não aponta para nada."""
    for prop, raw in node.props.items():
        if prop.endswith("-supply") or re.fullmatch(r"pinctrl-\d+", prop):
            cells = None
        elif prop.endswith("-gpios") or prop.endswith("-gpio"):
            cells = "#gpio-cells"
        elif prop in CELLS:
            cells = CELLS[prop]
        else:
            continue
        values, i = node.u32(prop), 0
        while i < len(values):
            target = by_phandle.get(values[i])
            i += 1
            if target is None:
                continue
            yield prop, target
            if cells:
                i += (target.u32(cells) or [0])[0]


def device_of(node):
    """O fw_devlink espera pelo ancestral mais próximo que vira dispositivo."""
    while node is not None and node.parent is not None:
        if "compatible" in node.props:
            return node
        node = node.parent
    return None


def own_nodes(node):
    """O dispositivo e os subnós que são dele, como os reguladores de um PMIC."""
    yield node
    for c in node.children:
        if "compatible" not in c.props:
            yield from own_nodes(c)


def closure(start, by_phandle):
    seen, queue, why = {start.path: start}, [start], {start.path: "armazenamento"}
    while queue:
        node = queue.pop(0)
        wanted = [(p, device_of(t)) for sub in own_nodes(node) for p, t in suppliers(sub, by_phandle)]
        wanted.append(("barramento", device_of(node.parent)))
        for prop, target in wanted:
            if target is not None and target.path not in seen:
                seen[target.path] = target
                why[target.path] = f"{prop} de {node.path.rsplit('/', 1)[-1]}"
                queue.append(target)
    return seen, why


def read_deps(root):
    deps = {}
    for line in (root / "modules.dep").read_text().splitlines():
        name, _, rest = line.partition(":")
        deps[Path(name).name] = [Path(d).name for d in rest.split()]
    return deps


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modules", type=Path, required=True, help="diretório com modules.dep e modules.alias")
    ap.add_argument("--image", type=Path, required=True, help="Image sem compressão")
    ap.add_argument("--dtb", type=Path, required=True)
    ap.add_argument("--load", type=Path, action="append", default=[], help="lista de módulos do primeiro estágio")
    ap.add_argument("--extra", action="append", default=[], help="módulo avulso do primeiro estágio")
    ap.add_argument("--options", type=Path)
    ap.add_argument("--installed", type=Path, help="pasta que vira vendor_dlkm, para achar módulo que sobrou de outra build")
    ap.add_argument("--storage", default="/soc@0/ufshc@1d84000")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    bad, warn = [], []
    try:
        deps = read_deps(args.modules)
        image = args.image.read_bytes()
        root = fdt.parse(args.dtb.read_bytes())
        builtin = {Path(x).stem.replace("-", "_") for x in (args.modules / "modules.builtin").read_text().split()}
        wanted = [w for f in args.load for w in f.read_text().split()] + args.extra
        stale = sorted({f.name for f in args.installed.rglob("*.ko")} - set(read_deps(args.installed))) if args.installed else []
    except (OSError, fdt.FdtError) as e:
        print(f"ERRO  {e}")
        return 2
    files = {f.name: f for f in args.modules.rglob("*.ko")}

    first = []
    for name in wanted:
        if name in deps:
            for m in [*reversed(deps[name]), name]:
                if m not in first:
                    first.append(m)
        elif Path(name).stem.replace("-", "_") in builtin:
            warn.append(f"{name} está na lista, mas já vem embutido")
        else:
            bad.append(f"{name} está na lista e não existe nesta compilação")
    for name in first:
        if name not in files:
            bad.append(f"{name} é dependência e não foi instalado")
    magic = {modinfo(f.read_bytes(), "vermagic")[0] for f in files.values()}
    if len(magic) != 1:
        bad.append(f"vermagic diferentes no mesmo conjunto: {sorted(magic)}")
    release = re.search(rb"Linux version (\S+)", image)
    if magic and release and release.group(1).decode() != next(iter(magic)).split()[0]:
        bad.append(f"o Image é {release.group(1).decode()} e os módulos são {next(iter(magic)).split()[0]}")

    raw = (args.modules / "modules.builtin.modinfo").read_bytes() if (args.modules / "modules.builtin.modinfo").exists() else b""
    inside = [m.decode("ascii", "replace") for m in re.findall(rb"\.alias=(of:[^\0]+)", raw)]
    alias = []
    for line in (args.modules / "modules.alias").read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1].startswith("of:"):
            alias.append((parts[1], parts[2]))
    stems = {Path(m).stem.replace("-", "_") for m in first}
    start = root.find(args.storage)
    if start is None:
        bad.append(f"{args.storage} não existe no DTB")
        nodes, why = {}, {}
    else:
        nodes, why = closure(start, fdt.phandles(root))
    for path, node in nodes.items():
        compatible = node.strings("compatible")
        if node.strings("status") not in ([], ["okay"], ["ok"]):
            bad.append(f"{path} está desligado e é preciso: {why[path]}")
            continue
        if any(c in CORE for c in compatible):
            state = "núcleo"
        elif any(fnmatch.fnmatchcase(f"of:NnameT(null)C{c}", p) for c in compatible for p in inside):
            state = "embutido"
        else:
            mods = {m for pattern, m in alias for c in compatible if fnmatch.fnmatchcase(f"of:NnameT(null)C{c}", pattern)}
            if mods & stems:
                state = "módulo do primeiro estágio: " + ", ".join(sorted(mods & stems))
            elif mods:
                state = "FALTA"
                bad.append(f"{path} ({why[path]}) usa {', '.join(sorted(mods))}, fora do primeiro estágio")
            elif any(image.find(c.encode() + b"\0") >= 0 for c in compatible):
                state = "embutido, sem alias"
            else:
                state = "sem driver"
                warn.append(f"{path} ({why[path]}): nenhum driver para {compatible[0]}")
        if args.verbose:
            print(f"      {path}: {state} ({why[path]})")
    for name in FILESYSTEMS:
        if name not in builtin and name not in stems:
            bad.append(f"{name} não está embutido nem no primeiro estágio")

    # O kernel.mk copia por cima e nunca apaga. O módulo que saiu da .config continua na imagem.
    if stale:
        bad.append(f"{args.installed} tem módulo de outra build: {', '.join(stale)}. Apague essa partição e a pasta _intermediates dela e compile de novo")

    if args.options:
        for line in args.options.read_text().splitlines():
            parts = line.split("#")[0].split()
            if not parts:
                continue
            if parts[0] != "options" or len(parts) < 3:
                bad.append(f"{args.options.name}: linha inesperada: {line}")
                continue
            ko = next((f for n, f in files.items() if Path(n).stem.replace("-", "_") == parts[1].replace("-", "_")), None)
            if ko is None:
                bad.append(f"{args.options.name}: o módulo {parts[1]} não existe")
                continue
            known = {t.split(":")[0] for t in modinfo(ko.read_bytes(), "parmtype")}
            for option in parts[2:]:
                if option.split("=")[0] not in known:
                    bad.append(f"{args.options.name}: {parts[1]} não tem o parâmetro {option.split('=')[0]}")

    print(f"      {len(files)} módulos, {len(wanted)} na lista, {len(first)} com dependências: {' '.join(first)}")
    print(f"      {len(nodes)} dispositivos entre o UFS e a raiz do DTB")
    for line in warn:
        print(f"AVISO {line}")
    for line in bad:
        print(f"FALHA {line}")
    if not bad:
        print("OK    o primeiro estágio tem os drivers do armazenamento")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
