#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Copia, pelo recovery, as partições que identificam um r8q e as imagens originais.

    tools/backup.py --out ~/backup-r8q

Só lê. Depois de cada cópia, o aparelho calcula o hash da partição outra vez e
os dois têm que bater. A pasta sai legível só para você e não pode ficar dentro
de um repositório Git, porque EFS e modem guardam IMEI e chaves.

Não há opção de restaurar: gravar o EFS errado deixa o aparelho sem rede.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_boot import boot_parts, overlays  # noqa: E402
from collect_logs import Adb, confirm, pick  # noqa: E402

# Sem estas, o aparelho pode perder IMEI e calibração, ou não ter como voltar.
REQUIRED = ("efs", "sec_efs", "persist", "mdm1m9kefs1", "mdm1m9kefs2", "mdm1m9kefs3", "boot", "recovery", "dtbo")
USEFUL = ("mdmddr", "vbmeta", "vbmeta_samsung", "modem", "apnhlos", "misc", "param", "steady", "persistent", "keydata", "keyrefuge")
IDENTITY = ("ro.boot.em.model", "ro.boot.bootloader", "ro.boot.revision", "ro.boot.flash.locked", "ro.boot.verifiedbootstate", "ro.build.version.release")
PANEL = "/sys/class/lcd/panel/lcd_type"  # só existe no kernel da Samsung
NODE = "/dev/block/by-name/"
SOURCES = Path(__file__).resolve().parent.parent / "research" / "r8q-sources.json"
CHUNK = 1 << 20


def inside_git(path):
    return any((p / ".git").exists() for p in (path, *path.parents))


def shell(adb, command, timeout=30):
    code, out, expired = adb.run(["shell", command], timeout)
    if code != 0 or expired:
        raise SystemExit(f"FALHA {command}: {'tempo esgotado' if expired else out.decode('utf-8', 'replace').strip()}")
    return out.decode("utf-8", "replace")


def copy(adb, name, target):
    """Devolve quantos bytes chegaram e o hash deles."""
    digest, done = hashlib.sha256(), 0
    with target.open("xb") as out:
        process = subprocess.Popen([*adb.base, "exec-out", f"cat {NODE}{name}"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        while chunk := process.stdout.read(CHUNK):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
        process.wait()
        out.flush()
        os.fsync(out.fileno())
    return done, digest.hexdigest()


def problems(out, sizes, declared):
    """O que impede de instalar o port neste aparelho, ou de voltar à ROM de antes com estas cópias."""
    for name in ("boot", "recovery", "cache", "super"):
        if sizes.get(name, 0) < declared[name]:
            yield f"{name} tem {sizes.get(name, 0)} bytes, e o port conta com {declared[name]}. Não instale."
    if overlays((out / "dtbo.img").read_bytes()) < 2:
        yield "dtbo.img não é o da Samsung, que tem um overlay por revisão de placa. Tire o original do firmware oficial deste modelo."
    try:
        own = boot_parts((out / "recovery.img").read_bytes())[0]["recovery_dtbo_size"]
    except ValueError:
        own = 0
    if not own:
        yield "este recovery não leva o próprio overlay. Ele pode não iniciar depois que o port trocar o dtbo."


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="pasta nova, fora de qualquer repositório")
    ap.add_argument("--add", action="append", default=[], metavar="PARTIÇÃO", help="copia mais uma, por exemplo super")
    ap.add_argument("--serial", help="escolhe o aparelho; não é gravado")
    ap.add_argument("--yes", action="store_true", help="não pergunta; a identidade do aparelho ainda é conferida")
    ap.add_argument("--adb", default="adb")
    ap.add_argument("--sources", type=Path, default=SOURCES, help=argparse.SUPPRESS)
    args = ap.parse_args()
    out = args.out.expanduser().resolve()
    for name in args.add:
        if not re.fullmatch(r"[a-z0-9_]+", name):
            ap.error(f"--add {name}: nome de partição inválido")
    if inside_git(out):
        raise SystemExit(f"{out} fica dentro de um repositório Git. Escolha outra pasta: a cópia tem IMEI e chaves.")
    if out.exists():
        raise SystemExit(f"{out} já existe. Use uma pasta nova para não misturar cópias.")
    try:
        serial, state = pick(args.adb, args.serial)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SystemExit(f"Não consegui usar o adb: {e}")
    if state != "recovery":
        raise SystemExit("Reinicie no recovery. Com o Android ligado, as partições mudam durante a cópia.")
    adb = Adb(args.adb, serial)
    confirm(adb, args.yes, "copiar as partições")

    present = shell(adb, f"ls {NODE}").split()
    missing = [n for n in (*REQUIRED, *args.add) if n not in present]
    if missing:
        raise SystemExit(f"FALHA o aparelho não tem {', '.join(missing)}. Nada foi copiado. Este pode não ser o modelo que o port conhece.")
    sizes = {}
    for name in present:
        size = shell(adb, f"blockdev --getsize64 {NODE}{name}").strip()
        if not size.isdigit():
            raise SystemExit(f"FALHA tamanho de {name}: {size}")
        sizes[name] = int(size)
    names = [n for n in dict.fromkeys((*REQUIRED, *USEFUL, *args.add)) if n in present]
    total = sum(sizes[n] for n in names)
    os.umask(0o077)
    out.mkdir(parents=True)
    if shutil.disk_usage(out).free < total + (1 << 30):
        out.rmdir()
        raise SystemExit(f"Falta espaço: a cópia tem {total / 1e9:.1f} GB.")
    panel = adb.run(["shell", f"cat {PANEL}"], 10)
    identity = [*((p, adb.prop(p)) for p in IDENTITY), ("painel", panel[1].decode("utf-8", "replace").strip() if panel[0] == 0 else "não lido")]
    (out / "identidade.txt").write_text("".join(f"{k}={v}\n" for k, v in identity), encoding="utf-8")
    (out / "tamanhos.txt").write_text("".join(f"{n} {sizes[n]}\n" for n in sorted(sizes)), encoding="utf-8")

    sums, bad = [], []
    for name in names:
        done, digest = copy(adb, name, out / f"{name}.img")
        again = shell(adb, f"sha256sum {NODE}{name}", 60 + sizes[name] // 10_000_000).split()[0]
        if done != sizes[name] or digest != again:
            bad.append(name)
            print(f"FALHA {name}: {done} de {sizes[name]} bytes, hash {'igual' if digest == again else 'diferente'}")
            continue
        sums.append(f"{digest}  {name}.img\n")
        print(f"OK    {name:15} {done:>14,}".replace(",", "."))
    (out / "SHA256SUMS").write_text("".join(sums), encoding="utf-8")
    if bad:
        print(f"\n{len(bad)} cópia(s) não conferem: {', '.join(bad)}. Desmonte essas partições no recovery, apague {out} e repita.")
        return 1
    for note in problems(out, sizes, json.loads(args.sources.read_text(encoding="utf-8"))["partitions"]):
        print(f"AVISO {note}")
    print(f"\nPronto: {out}, {total / 1e6:.0f} MB. Guarde uma segunda cópia fora deste computador e não envie a ninguém.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
