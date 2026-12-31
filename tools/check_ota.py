#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audita o ZIP da OTA completa sem executar nada dele.

    tools/check_ota.py "$OUT"/crDroidAndroid-17.0-*.zip

Lê o script de instalação e reprova o que não foi revisado: comando novo,
partição fora da lista, ordem trocada, hash que não bate, OTA incremental ou
arquivo inesperado, como firmware. Os scripts que o recovery roda como root
(r8q-install.sh e o backuptool do crDroid) têm que ser os que foram lidos,
identificados pelo hash em research/r8q-sources.json.

Nunca rode o instalador no computador para testar: ele formata a partição cache e
grava em boot e dtbo. Uma aprovação aqui não prova que a instalação funciona.

Saída: 0 aprovado, 1 reprovado, 2 arquivo inválido.
"""

import argparse
import hashlib
import json
import re
import ssl
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_boot  # noqa: E402
import check_super  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE = 4096
SCRIPT = "META-INF/com/google/android/updater-script"
HELPER = "/tmp/r8q-install.sh"
BACKUP = "/tmp/install/bin/backuptool.sh"
CERT = "META-INF/com/android/otacert"
# SHA-256 de build/make/target/product/security/testkey.x509.pem. A chave privada dela é pública.
TESTKEY = "a40da80a59d170caa950cf15c18c454d47a39b26989d8b640ecd745ba71bf5dc"
COMMANDS = {
    "abort", "assert", "block_image_update", "delete_recursive", "getprop", "ifelse", "map_partition", "package_extract_dir",
    "package_extract_file", "run_program", "set_metadata", "set_metadata_recursive", "set_progress", "show_progress", "ui_print",
    "unmap_partition", "unmount", "update_dynamic_partitions",
}  # fmt: skip
DELETED = {"/data/system/package_cache", "/data/resource-cache"}
STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')


class Report:
    def __init__(self):
        self.failed = 0

    def __call__(self, good, text, detail=""):
        self.failed += not good
        print(f"{'OK   ' if good else 'FALHA'} {text}{'' if good or not detail else ': ' + detail}")

    def note(self, text):
        print(f"AVISO {text}")


def helper_calls(script, verb):
    """Posição e argumentos de cada chamada ao instalador auxiliar. Ela aparece duas vezes, uma por shell."""
    found = {}
    for m in re.finditer(rf'run_program\("(/system/bin/sh|/sbin/sh)", "{re.escape(HELPER)}", "{verb}"((?:, "[^"]*")*)\)', script):
        args = tuple(STRING.findall(m[2]))
        found.setdefault(args, []).append((m.start(), m[1]))
    return [(places[0][0], args) for args, places in found.items() if {s for _, s in places} == {"/system/bin/sh", "/sbin/sh"}]


def check(archive, sources, rep):
    names = set(archive.namelist())
    limits = sources["partitions"]
    logical = limits["logical"]
    script = archive.read(SCRIPT).decode()
    code = STRING.sub('""', "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#")))

    # Conteúdo
    parts = "|".join(logical)
    allowed = re.compile(rf"META-INF/.*|({parts})\.(transfer\.list|new\.dat(\.br)?|patch\.dat)|(boot|dtbo|recovery)\.img|"
                         r"dynamic_partitions_op_list|unsparse_super_empty\.img|r8q-install\.sh|install/bin/backuptool\.(sh|functions)")  # fmt: skip
    extra = sorted(n for n in names if not n.endswith("/") and not allowed.fullmatch(n))
    rep(not extra, "só há arquivos esperados no ZIP", ", ".join(extra[:5]))
    changed = [n for n, f in sources["installer"]["files"].items()
               if n not in names or hashlib.sha256(archive.read(n)).hexdigest() != f["sha256"]]  # fmt: skip
    rep(not changed, "os scripts executados são os que foram revisados", ", ".join(changed))
    meta = dict(line.split("=", 1) for line in archive.read("META-INF/com/android/metadata").decode().splitlines() if "=" in line)
    rep(meta.get("pre-device") == sources["device"]["codename"], "o metadata pede o r8q", str(meta.get("pre-device")))

    # Assinatura. O crDroid grava ro.build.tags=release-keys em toda build, então só o certificado serve de prova.
    if CERT in names:
        key = hashlib.sha256(ssl.PEM_cert_to_DER_cert(archive.read(CERT).decode())).hexdigest()
        if key == TESTKEY:
            rep.note("assinada com a chave de teste pública do AOSP. Qualquer pessoa assina app de sistema ou OTA para esta build: não distribua")
        else:
            print(f"      certificado declarado: {key}")
    else:
        rep.note("a OTA não está assinada")

    # Tipo
    patches = [n for n in names if n.endswith(".patch.dat") and archive.getinfo(n).file_size]
    rep("pre-build" not in meta and not patches, "é uma OTA completa, não incremental", ", ".join(patches) or "pre-build no metadata")

    # Comandos
    unknown = sorted(set(re.findall(r"\b([a-z_0-9]+)\(", code)) - COMMANDS)
    rep(not unknown, "só usa comandos revisados", ", ".join(unknown))
    programs = set(re.findall(r'run_program\("([^"]*)", "([^"]*)"', script))
    shells = ("/system/bin/sh", "/sbin/sh")
    odd = sorted(f"{p} {a}" for p, a in programs if not (p == BACKUP or (p in shells and a in ("-c", HELPER))))
    odd += [c for c in re.findall(r'run_program\("[^"]*", "-c", "([^"]*)"', script) if c != "exit 0"]
    rep(not odd, "só executa o instalador auxiliar e o backuptool", ", ".join(odd))
    wiped = sorted(set(re.findall(r'delete_recursive\("([^"]*)"', script)) - DELETED)
    rep(not wiped, "não apaga dados do usuário", ", ".join(wiped))
    nodes = set(re.findall(r"/dev/[^\s\"]*", script))
    rep(nodes == {"/dev/block/by-name/dtbo", "/dev/block/by-name/boot"}, "só grava direto em dtbo e boot", ", ".join(sorted(nodes)))
    mapped = set(re.findall(r'map_partition\("([^"]*)"', script))
    rep(mapped == set(logical), "as partições lógicas são as sete do r8q", ", ".join(sorted(mapped ^ set(logical))))

    # Ordem
    steps = [("a checagem do aparelho", [script.find('getprop("ro.product.device") == "r8q"')])]
    prepare, ready = helper_calls(script, "prepare"), helper_calls(script, "ready")
    verify = {args[0]: (pos, args[1:]) for pos, args in helper_calls(script, "verify") if args}
    write = {n: script.find(f'package_extract_file("{n}.img", "/dev/block/by-name/{n}")') for n in ("dtbo", "boot")}
    steps += [("o preparo", [p for p, _ in prepare]), ("a tabela lógica", [script.find("update_dynamic_partitions(")]),
              ("as sete imagens", [m.start() for m in re.finditer(r"block_image_update\(", script)]),
              ("a conferência do dtbo no aparelho", [p for p, _ in ready]), ("a gravação do dtbo", [write["dtbo"]]),
              ("o hash do dtbo", [verify.get("dtbo", (-1,))[0]]), ("a gravação do boot", [write["boot"]]),
              ("o hash do boot", [verify.get("boot", (-1,))[0]]), ("a desmontagem do cache", [p for p, _ in helper_calls(script, "unmount")])]  # fmt: skip
    last, wrong = -1, []
    for name, where in steps:
        if not where or min(where) < 0:
            wrong.append(f"falta {name}")
        elif min(where) < last:
            wrong.append(f"{name} fora de ordem")
        else:
            last = max(where)
    if len(steps[3][1]) != len(logical):
        wrong.append(f"{len(steps[3][1])} imagens lógicas gravadas")
    rep(not wrong, "a ordem é aparelho, preparo, super, dtbo, boot", "; ".join(wrong))

    # Valores
    images = {n: archive.read(f"{n}.img") if f"{n}.img" in names else b"" for n in ("boot", "dtbo")}
    rep([a for _, a in prepare] == [(str(limits["boot"]), str(len(images["dtbo"])))], "o preparo confere o tamanho de boot e dtbo", str(prepare))
    rep([a for _, a in ready] == [("dtbo", str(len(images["dtbo"])))], "o dtbo só é gravado se couber", str(ready))
    for name, data in images.items():
        good = (str(len(data) // PAGE), hashlib.sha256(data).hexdigest())
        rep(verify.get(name, (0, ()))[1] == good, f"o hash conferido no aparelho é o do {name}.img do ZIP")

    # Tabela lógica
    ops = [line.split() for line in archive.read("dynamic_partitions_op_list").decode().splitlines() if line and line[0] != "#"]
    sizes = {o[1]: int(o[2]) for o in ops if o[0] == "resize"}
    groups = [o for o in ops if o[0] == "add_group"]
    rep(ops[:1] == [["remove_all_groups"]] and len(groups) == 1 and int(groups[0][2]) == limits["group"], "a tabela lógica é refeita com um grupo do tamanho certo", str(groups))
    rep(set(sizes) == set(logical) and sum(sizes.values()) <= limits["group"], "as imagens cabem no grupo", f"{sum(sizes.values())} de {limits['group']}")
    if "unsparse_super_empty.img" in names:
        try:
            problems = check_super.table_problems(check_super.lp_table(archive.read("unsparse_super_empty.img")), limits)
        except (check_super.ImageError, IndexError) as e:
            problems = [str(e)]
        rep(not problems, "a tabela vazia que será gravada no super é a do r8q", "; ".join(problems))
    bad = []
    for name in logical:
        lines = archive.read(f"{name}.transfer.list").decode().split("\n") if f"{name}.transfer.list" in names else ["ausente"]
        used = {line.split(" ")[0] for line in lines[4:] if line}
        if used - {"erase", "new", "zero"} or not lines[0].isdigit():
            bad.append(f"{name}: {', '.join(sorted(used)) or lines[0]}")
    rep(not bad, "as imagens lógicas são gravadas inteiras", "; ".join(bad))

    # Imagens
    with tempfile.TemporaryDirectory(prefix="r8q-ota-") as tmp:
        inner = check_boot.Report()
        for name, data in images.items():
            (Path(tmp) / name).write_bytes(data)
        base = (check_boot.check_image(inner, "boot", Path(tmp) / "boot", limits["boot"], [], False) or {}).get("dtb", b"")
        check_boot.check_dtbo(inner, "dtbo", (Path(tmp) / "dtbo").read_bytes(), [limits["dtbo"], limits["dtbo_downstream"]], base)
    rep(not inner.failed, "boot.img e dtbo.img passam em check_boot")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zip", type=Path)
    ap.add_argument("--sources", type=Path, default=ROOT / "research/r8q-sources.json")
    args = ap.parse_args()
    rep = Report()
    try:
        with zipfile.ZipFile(args.zip) as archive:
            check(archive, json.loads(args.sources.read_text(encoding="utf-8")), rep)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        print(f"ERRO  {args.zip}: {e}")
        return 2
    print(f"\n{'REPROVADO' if rep.failed else 'APROVADO'}: {rep.failed} falha(s). O script foi lido, não executado.")
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
