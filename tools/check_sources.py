#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confere o manifesto aditivo do r8q contra as fontes fixadas. Funciona offline.

  check_sources.py                       só o manifesto local e o JSON
  check_sources.py --base base.xml       também colisões com o manifesto do crDroid
                                         ("repo manifest" antes de instalar o local)
  check_sources.py --planned planned.xml base e local já combinados pelo Repo
  check_sources.py --effective lock.xml  resultado de "repo manifest -r": todo SHA
                                         tem que ser o do recorte pesquisado

Sai com 0 se tudo confere, 1 se algo diverge e 2 se um arquivo não puder ser lido.
Uma divergência em --effective pode ser legítima. Revise a diferença entre os dois
SHAs e só então atualize research/r8q-sources.json.
"""

import argparse
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHA = re.compile(r"[0-9a-f]{40}")
LOCAL_ELEMENTS = {"remote", "project"}


class Unreadable(Exception):
    pass


class Manifest:
    """Um manifesto Repo com os valores padrão já aplicados."""

    def __init__(self, path):
        try:
            text = pathlib.Path(path).read_bytes()
        except OSError as e:
            raise Unreadable(f"{path}: {e.strerror}") from e
        # O Repo não usa DTD. Uma entidade aqui só pode ser erro ou ataque.
        if b"<!DOCTYPE" in text or b"<!ENTITY" in text:
            raise Unreadable(f"{path}: DTD e entidades não são aceitas")
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            raise Unreadable(f"{path}: XML inválido: {e}") from e
        if root.tag != "manifest":
            raise Unreadable(f"{path}: a raiz é <{root.tag}>, esperado <manifest>")
        self.path = path
        self.elements = [e.tag for e in root]
        self.remotes = {r.get("name"): dict(r.attrib) for r in root.findall("remote")}
        default = root.find("default")
        self.default = dict(default.attrib) if default is not None else {}
        self.projects = [self._project(p) for p in root.findall("project")]

    def _project(self, p):
        remote = p.get("remote") or self.default.get("remote")
        revision = p.get("revision") or self.remotes.get(remote, {}).get("revision") or self.default.get("revision")
        name = p.get("name")
        return {
            "path": (p.get("path") or name or "").rstrip("/"),
            "has_path": p.get("path") is not None,
            "name": name,
            "remote": remote,
            "revision": revision,
            "upstream": p.get("upstream"),
            "groups": p.get("groups"),
            "dests": [e.get("dest") for e in p if e.tag in ("linkfile", "copyfile")],
        }

    def by_path(self):
        return {p["path"]: p for p in self.projects}


def branch(ref):
    return ref[len("refs/heads/") :] if ref and ref.startswith("refs/heads/") else ref


def duplicates(values):
    seen, twice = set(), []
    for v in values:
        if v in seen and v not in twice:
            twice.append(v)
        seen.add(v)
    return twice


def parents(path):
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def check_forbidden(projects, sources):
    return [
        f"{p['path']}: não pode entrar neste checkout ({sources['forbidden_paths'][p['path']]})"
        for p in projects
        if p["path"] in sources["forbidden_paths"]
    ]


def check_unique(projects):
    errors = [f"{p}: caminho repetido" for p in duplicates(p["path"] for p in projects)]
    errors += [f"{d}: destino de linkfile ou copyfile repetido" for d in duplicates(d for p in projects for d in p["dests"])]
    return errors


def check_local(local, sources):
    errors = [f"<{e}> não é aceito: o manifesto só pode acrescentar" for e in local.elements if e not in LOCAL_ELEMENTS]
    errors += check_unique(local.projects) + check_forbidden(local.projects, sources)

    for name, fetch in sources["remotes"].items():
        got = local.remotes.get(name, {}).get("fetch")
        if got != fetch:
            errors.append(f"remote {name}: fetch é {got}, esperado {fetch}")
    for name, r in local.remotes.items():
        if name not in sources["remotes"]:
            errors.append(f"remote {name}: não está em r8q-sources.json")
        if not (r.get("fetch") or "").startswith("https://"):
            errors.append(f"remote {name}: precisa usar https")

    have = local.by_path()
    want = {a["path"]: a for a in sources["additions"]}
    platform = {p["path"] for p in sources["platform"]}
    for p in local.projects:
        path = p["path"]
        if not p["has_path"]:
            errors.append(f"{path}: falta o atributo path")
        if not SHA.fullmatch(p["revision"] or ""):
            errors.append(f"{path}: revision precisa ser um SHA completo, é {p['revision']}")
        if not p["upstream"]:
            errors.append(f"{path}: falta upstream, sem ele 'repo sync -c' não acha o SHA")
        if path in platform:
            errors.append(f"{path}: é um projeto da plataforma. Use o do crDroid e um patch")
        elif path not in want:
            errors.append(f"{path}: não está em r8q-sources.json")
    for path, a in want.items():
        if path not in have:
            errors.append(f"{path}: falta no manifesto")
            continue
        for key in ("name", "remote", "revision", "upstream", "groups"):
            if have[path][key] != a.get(key):
                errors.append(f"{path}: {key} é {have[path][key]}, esperado {a.get(key)}")
    return errors


def check_platform(projects, sources, locked):
    """Os dez projetos que o manifesto de origem troca, mais vendor/lineage."""
    errors = []
    vendor = sources["rom"]["vendor"]
    wanted = [(p["path"], p["crdroid"]) for p in sources["platform"]] + [(vendor["path"], vendor)]
    for path, w in wanted:
        p = projects.get(path)
        if not p:
            errors.append(f"{path}: o crDroid deixou de ter este projeto")
            continue
        if (p["name"], p["remote"]) != (w["name"], w["remote"]):
            errors.append(f"{path}: vem de {p['remote']}:{p['name']}, esperado {w['remote']}:{w['name']}")
        elif SHA.fullmatch(p["revision"] or ""):
            if p["revision"] != w["revision"]:
                errors.append(f"{path}: está em {p['revision']}, o recorte é {w['revision']}. Revise a diferença")
        elif locked:
            errors.append(f"{path}: {p['revision']} não é um SHA")
        elif branch(p["revision"]) != w["branch"]:
            errors.append(f"{path}: segue {p['revision']}, esperado {w['branch']}")
    return errors


def check_base(base, local, sources):
    errors = check_unique(base.projects) + check_forbidden(base.projects, sources)
    theirs = base.by_path()
    ours = local.by_path()
    for name, r in local.remotes.items():
        if name in base.remotes and base.remotes[name].get("fetch") != r.get("fetch"):
            errors.append(f"remote {name}: o crDroid já usa este nome para {base.remotes[name].get('fetch')}")
    for path in ours:
        if path in theirs:
            errors.append(f"{path}: já existe no crDroid como {theirs[path]['name']}")
        errors += [f"{path}: fica dentro de {up}, do crDroid" for up in parents(path) if up in theirs]
    for path in theirs:
        errors += [f"{path}: fica dentro de {up}, do manifesto local" for up in parents(path) if up in ours]
    dests = {d for p in base.projects for d in p["dests"]}
    errors += [f"{d}: o crDroid já cria este arquivo" for p in local.projects for d in p["dests"] if d in dests]
    return errors + check_platform(theirs, sources, locked=False)


def check_merged(merged, sources, locked):
    errors = check_unique(merged.projects) + check_forbidden(merged.projects, sources)
    have = merged.by_path()
    for a in sources["additions"]:
        p = have.get(a["path"])
        if not p:
            errors.append(f"{a['path']}: falta no checkout")
        elif p["name"] != a["name"]:
            errors.append(f"{a['path']}: vem de {p['name']}, esperado {a['name']}")
        elif p["revision"] != a["revision"]:
            errors.append(f"{a['path']}: está em {p['revision']}, o recorte é {a['revision']}. Revise a diferença")
    errors += check_platform(have, sources, locked)
    if locked:
        for p in merged.projects:
            rev = p["revision"] or ""
            if not SHA.fullmatch(rev) and not rev.startswith("refs/tags/"):
                errors.append(f"{p['path']}: {rev or 'sem revisão'} pode mudar, use um SHA ou uma tag")
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--manifest", type=pathlib.Path, default=ROOT / "manifests/r8q-mainline.xml")
    ap.add_argument("--sources", type=pathlib.Path, default=ROOT / "research/r8q-sources.json")
    ap.add_argument("--base", type=pathlib.Path)
    ap.add_argument("--planned", type=pathlib.Path)
    ap.add_argument("--effective", type=pathlib.Path)
    args = ap.parse_args()

    failed = False

    def report(what, errors, ok):
        nonlocal failed
        failed |= bool(errors)
        print(f"{'FALHOU' if errors else 'OK':6} {what}: {f'{len(errors)} problemas' if errors else ok}")
        for e in errors:
            print(f"       {e}")

    try:
        sources = json.loads(args.sources.read_text())
        local = Manifest(args.manifest)
        report("manifesto local", check_local(local, sources), f"{len(local.projects)} projetos com SHA fixo")
        if args.base:
            base = Manifest(args.base)
            total = len(base.projects) + len(local.projects)
            report("base do crDroid", check_base(base, local, sources), f"{len(base.projects)} projetos, {total} com o local, sem colisões")
        if args.planned:
            m = Manifest(args.planned)
            report("manifesto combinado", check_merged(m, sources, locked=False), f"{len(m.projects)} projetos")
        if args.effective:
            m = Manifest(args.effective)
            report("manifesto efetivo", check_merged(m, sources, locked=True), f"{len(m.projects)} projetos, igual ao recorte")
    except (Unreadable, OSError, json.JSONDecodeError) as e:
        print(f"ERRO   {e}", file=sys.stderr)
        return 2
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
