# SPDX-License-Identifier: Apache-2.0
"""tools/check_sources.py: o manifesto do repositório passa e cada defeito reprova."""
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = json.loads((ROOT / "research/r8q-sources.json").read_text(encoding="utf-8"))
LOCAL = (ROOT / "manifests/r8q-mainline.xml").read_text(encoding="utf-8")
FIRST = SOURCES["additions"][0]["path"]


def crdroid(extra="", without=(), locked=False):
    """Recorte do manifesto do crDroid só com o que o verificador consulta."""
    vendor = SOURCES["rom"]["vendor"]
    projects = [(p["path"], p["crdroid"]) for p in SOURCES["platform"]] + [(vendor["path"], vendor)]
    rows = [
        f'<project path="{path}" name="{p["name"]}" remote="{p["remote"]}" revision="{p["revision"] if locked else p["branch"]}"/>'
        for path, p in projects if path not in without
    ]  # fmt: skip
    return f'<manifest><remote name="github" fetch="https://github.com/"/><remote name="crdroid" fetch="https://github.com/"/>{"".join(rows)}{extra}</manifest>'


def merged(locked=True, change=lambda p: None):
    extra = ""
    for a in SOURCES["additions"]:
        p = {k: a[k] for k in ("path", "name", "remote", "revision")}
        change(p)
        if p:
            extra += "<project " + " ".join(f'{k}="{v}"' for k, v in p.items()) + "/>"
    return crdroid(extra, locked=locked)


class Sources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-src-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)

    def run_tool(self, **files):
        args = []
        for flag, text in files.items():
            (self.top / flag).write_text(text, encoding="utf-8")
            args += [f"--{flag}", str(self.top / flag)]
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/check_sources.py"), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return r.returncode, r.stdout.decode()

    def refuse(self, text, code=1, **files):
        with self.subTest(text):
            got, out = self.run_tool(**files)
            self.assertEqual(got, code, out)
            self.assertIn(text, out)

    def edit(self, change):
        root = ET.fromstring(LOCAL)
        change(root)
        return ET.tostring(root, encoding="unicode")

    def test_manifesto_do_repositorio(self):
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertIn(f"{len(SOURCES['additions'])} projetos com SHA fixo", out)

    def test_defeitos_do_manifesto_local(self):
        project = lambda r: r.find(f"project[@path='{FIRST}']")  # noqa: E731
        for change, text in (
            (lambda r: project(r).set("revision", "lineage-24.0"), "SHA completo"),
            (lambda r: project(r).set("revision", "0" * 40), "esperado"),
            (lambda r: project(r).attrib.pop("upstream"), "falta upstream"),
            (lambda r: project(r).attrib.pop("path"), "falta o atributo path"),
            (lambda r: r.append(project(r)), "caminho repetido"),
            (lambda r: r.remove(project(r)), "falta no manifesto"),
            (lambda r: r.append(ET.Element("remove-project", name="platform/frameworks/base")), "só pode acrescentar"),
            (lambda r: r.append(ET.Element("extend-project", name="x")), "só pode acrescentar"),
            (lambda r: r.find("remote").set("fetch", "http://example.com"), "precisa usar https"),
            (lambda r: r.append(ET.Element("remote", name="outro", fetch="https://example.com")), "não está em r8q-sources.json"),
            (lambda r: project(r).set("path", "frameworks/base"), "é um projeto da plataforma"),
            (lambda r: project(r).set("path", "kernel/samsung/sm8250"), "kernel downstream"),
            (lambda r: project(r).set("path", "device/samsung/r8s"), "variante Exynos"),
        ):
            self.refuse(text, manifest=self.edit(change))

    def test_xml_ruim(self):
        self.refuse("XML inválido", code=2, manifest="<manifest>")
        self.refuse("esperado <manifest>", code=2, manifest="<outro/>")
        self.refuse("DTD e entidades", code=2, manifest='<!DOCTYPE x [<!ENTITY a "b">]><manifest/>')

    def test_base(self):
        code, out = self.run_tool(base=crdroid())
        self.assertEqual(code, 0, out)
        self.refuse("já existe no crDroid", base=crdroid(f'<project path="{FIRST}" name="x"/>'))
        self.refuse("do manifesto local", base=crdroid(f'<project path="{FIRST}/sub" name="x"/>'))
        self.refuse(f"fica dentro de {FIRST.split('/')[0]}, do crDroid", base=crdroid(f'<project path="{FIRST.split("/")[0]}" name="x"/>'))
        self.refuse("deixou de ter este projeto", base=crdroid(without=("frameworks/native",)))
        self.refuse("já usa este nome", base=crdroid('<remote name="Mainline" fetch="https://example.com"/>'))
        self.refuse("blobs downstream", base=crdroid('<project path="vendor/samsung/r8q" name="x"/>'))

    def test_efetivo(self):
        code, out = self.run_tool(effective=merged())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.run_tool(planned=merged(locked=False))[0], 0)
        self.refuse("não é um SHA", effective=merged(locked=False))

        def moved(p):
            if p["path"] == FIRST:
                p["revision"] = "1" * 40

        self.refuse("Revise a diferença", effective=merged(change=moved))
        self.refuse("falta no checkout", effective=merged(change=lambda p: p.clear() if p["path"] == FIRST else None))
        self.refuse("pode mudar", effective=merged().replace("</manifest>", '<project path="x" name="x" revision="main"/></manifest>'))


if __name__ == "__main__":
    unittest.main()
