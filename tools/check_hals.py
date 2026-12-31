#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Diz em que estado está cada HAL de research/hals.json.

    tools/check_hals.py                       confere os dados
    tools/check_hals.py --table               as tabelas de docs/hal-matrix.md
    tools/check_hals.py --out $ANDROID_PRODUCT_OUT      o que a build fez e empacotou
    tools/check_hals.py --logs PASTA          o que roda e está registrado no aparelho

PASTA é uma coleta de tools/collect_logs.py. "Ativo" só diz que o serviço registrou a
interface. Nenhuma opção aqui prova que a função funciona: isso é o teste da tabela.
"""

import argparse
import collections
import json
import re
import sys
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {"hal", "area", "interfaces", "packages", "source", "service", "file", "user", "label", "libs", "nodes", "base", "candidate",
          "test", "performance", "decision", "proof"}  # fmt: skip


def load(groups=()):
    data = json.loads((ROOT / "research/hals.json").read_text(encoding="utf-8"))
    for row in data["hals"]:
        for name, change in row.pop("group", {}).items():
            if name in groups:
                row |= change
                row["file"] = row["file"].rpartition("/")[0] + "/" + change["packages"][0]
    return data


def revisions():
    root = ElementTree.parse(next((ROOT / "manifests/lock").glob("*.xml"))).getroot()
    return {p.get("path") or p.get("name"): p.get("revision") for p in root.findall("project")}


def services(row):
    """pacote.IInterface/instância, como `service list` mostra."""
    return [re.sub(r"@\d+::", ".", i) for i in row["interfaces"]]


def problems(data):
    found, pinned = [], revisions()
    for row in data["hals"]:
        found += [f"{row['hal']}: falta {f}" for f in sorted(FIELDS - row.keys())]
        found += [f"{row['hal']}: {i} não está no formato pacote@versão::IInterface/instância" for i in row["interfaces"] if not re.fullmatch(r"[\w.]+@\d+::I\w+/[\w/]+", i)]
        if row["source"] not in pinned or row["source"] not in data["licenses"]:
            found.append(f"{row['hal']}: {row['source']} não está no recorte ou não tem licença")
        if row["packages"] and not row["file"]:
            found.append(f"{row['hal']}: pacote sem arquivo")
    # Dois donos para a mesma instância, o mesmo APEX ou o mesmo serviço do init nunca funcionam juntos.
    for what, values in {
        "a interface": [s for r in data["hals"] for s in services(r)], "o pacote": [p for r in data["hals"] for p in r["packages"]],
        "o APEX": [r["apex"] for r in data["hals"] if r.get("apex")], "o serviço": [r["service"] for r in data["hals"] if r["service"]],
    }.items():  # fmt: skip
        found += [f"{what} {v} tem mais de um dono" for v, n in collections.Counter(values).items() if n > 1]
    return found


def interfaces(row):
    names = {}
    for name, version, rest in (re.fullmatch(r"([\w.]+)@(\d+)::(.*)", i).groups() for i in row["interfaces"]):
        names.setdefault((name.removeprefix("android.hardware."), version), []).append(f"`{rest}`")
    return "<br>".join(f"{n} v{v}: {', '.join(i)}" for (n, v), i in names.items()) or "nenhuma"


def tables(data):
    pinned = revisions()

    def origin(row):
        pin = pinned[row["source"]]
        return f"`{row['source']}`<br>{pin[:12] if re.fullmatch('[0-9a-f]{40}', pin) else pin.removeprefix('refs/tags/')}"

    code = lambda text: f"`{text}`" if text else "nenhum"  # noqa: E731
    parts = {
        "Quem faz cada função": {
            "HAL": lambda r: r["hal"], "Interface AIDL": interfaces, "Faixa na matriz": lambda r: r.get("range", "não se aplica"), "Implementação": lambda r: r["base"],
            "Origem": origin, "Licença": lambda r: data["licenses"][r["source"]], "Candidata": lambda r: r["candidate"], "Decisão": lambda r: r["decision"]},
        "Do que cada um depende": {
            "HAL": lambda r: r["hal"], "Serviço do init": lambda r: code(r["service"]), "Arquivo": lambda r: code(r["file"]), "Usuário": lambda r: r["user"] or "nenhum", "SELinux": lambda r: code(r["label"]),
            "Bibliotecas": lambda r: r["libs"], "Nós e kernel": lambda r: r["nodes"]},
        "Como provar": {
            "HAL": lambda r: r["hal"], "Prova até agora": lambda r: r["proof"], "Teste no aparelho": lambda r: r["test"], "Desempenho": lambda r: r["performance"],
            "VTS": lambda r: "<br>".join(f"`{t}`" for t in r["vts"]) or "nenhum"},
    }  # fmt: skip
    text = []
    for title, columns in parts.items():
        text += [f"### {title}", "", "| " + " | ".join(columns) + " |", "|" + " --- |" * len(columns)]
        text += ["| " + " | ".join(get(row).replace("|", "\\|") for get in columns.values()) + " |" for row in data["hals"]] + [""]
    return "\n".join(text)


def apex_name(path):
    """O nome em apex_manifest.pb, que decide a pasta em /apex: é o campo 1 da mensagem."""
    with zipfile.ZipFile(path) as z:
        blob = z.read("apex_manifest.pb")
    return blob[2 : 2 + blob[1]].decode() if blob[:1] == b"\n" else ""


def built(data, out):
    """Por HAL, se o arquivo existe em OUT e se está na lista de uma imagem. E os APEX que brigam pela mesma pasta."""
    listed = {line.split()[-1] for f in out.glob("installed-files*.txt") for line in f.read_text(encoding="utf-8").splitlines() if line.strip()}
    known = json.loads((out / "module-info.json").read_text(encoding="utf-8"))
    mounts = collections.defaultdict(list)
    for path in sorted((*out.glob("*/apex/*.apex"), *out.glob("*/apex/*.capex"))):
        mounts[apex_name(path)].append("/" + path.relative_to(out).as_posix())
    states = {}
    for row in data["hals"]:
        if not row["packages"]:
            continue
        if row["file"].startswith("/apex/"):
            files = mounts.get(row["file"].split("/")[2], [])
        else:
            folder, brace, names = row["file"].partition("{")
            files = [folder + n for n in names.rstrip("}").split(",")] if brace else [folder]
        exists = bool(files) and all((out / f.lstrip("/")).exists() for f in files)
        states[row["hal"]] = {"compilado": exists and any(p in known for p in row["packages"]), "empacotado": exists and all(f in listed for f in files)}
    return states, {name: files for name, files in mounts.items() if len(files) > 1}


def running(data, folder):
    init, binder = ((folder / f).read_text(encoding="utf-8", errors="replace") for f in ("init.txt", "servicos.txt"))
    state = dict(re.findall(r"\[init\.svc\.([^\]]+)\]: \[(\w+)\]", init))
    names = set(re.findall(r"^\d+\s+(\S+): \[", binder, re.M))
    return {
        r["hal"]: {"rodando": not r["service"] or state.get(r["service"]) == "running", "registrado": all(s in names for s in services(r))}
        for r in data["hals"] if r["packages"] and (r["service"] or r["interfaces"]) and not r.get("on_demand")
    }  # fmt: skip


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--table", action="store_true", help="imprime as tabelas da documentação")
    ap.add_argument("--out", type=Path, metavar="DIR", help="pasta do produto na saída da build")
    ap.add_argument("--logs", type=Path, metavar="DIR", help="coleta de tools/collect_logs.py")
    ap.add_argument("--group", action="append", default=[], help="grupo opcional de patches que a build usou")
    args = ap.parse_args()
    data = load(args.group)
    bad = problems(data)
    for text in bad:
        print(f"FALHA {text}")
    if args.table:
        print(tables(data))
        return 1 if bad else 0
    states, twice = {}, {}
    try:
        if args.out:
            states, twice = built(data, args.out)
        if args.logs:
            for hal, more in running(data, args.logs).items():
                states.setdefault(hal, {}).update(more)
    except FileNotFoundError as e:
        print(f"REPROVADO: falta {e.filename}")
        return 1
    for hal, state in states.items():
        print(f"{'OK   ' if all(state.values()) else 'FALHA'} {hal}: {', '.join(('' if yes else 'não ') + name for name, yes in state.items())}")
    for name, files in twice.items():
        print(f"FALHA /apex/{name} tem mais de um dono: {', '.join(files)}")
    failed = len(bad) + len(twice) + sum(not all(s.values()) for s in states.values())
    print(f"{'REPROVADO' if failed else 'APROVADO'}: {len(data['hals'])} HALs, {failed} falha(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
