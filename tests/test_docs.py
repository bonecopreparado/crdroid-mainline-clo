# SPDX-License-Identifier: Apache-2.0
"""A documentação não pode divergir da série de patches nem apontar para arquivo que não existe."""
import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Docs(unittest.TestCase):
    def test_ports_cita_todo_commit_portado(self):
        text = (ROOT / "research/PORTS.md").read_text(encoding="utf-8")
        series = json.loads((ROOT / "patches/series.json").read_text(encoding="utf-8"))
        for project in series["projects"]:
            for patch in project["patches"]:
                for commit in patch["origin"]["commits"]:
                    row = next((line for line in text.splitlines() if commit in line and line.startswith("|")), "")
                    self.assertTrue(row, f"{commit} não está em PORTS.md")
                    if patch["origin"]["kind"] == "cherry-pick":
                        self.assertIn(f"**{patch['decision']}**", row)

    def test_links_locais_existem(self):
        for doc in [*ROOT.glob("*.md"), *ROOT.glob("docs/**/*.md"), *ROOT.glob("research/*.md")]:
            text = doc.read_text(encoding="utf-8")
            for link in re.findall(r"\]\((?!https?://|#)([^)#\s]+)", text):
                with self.subTest(doc=doc.name, link=link):
                    self.assertTrue((doc.parent / link).exists())

    def test_comandos_citados_existem(self):
        """Todo tools/... e tests/... citado na documentação existe, e o que é programa pode ser executado."""
        texts = [*ROOT.glob("*.md"), *ROOT.glob("docs/**/*.md"), *ROOT.glob("tools/*"), *ROOT.glob("tests/**/*.sh")]
        for doc in texts:
            if not doc.is_file():
                continue
            for name in sorted(set(re.findall(r"(?<![\w/.-])((?:tools|tests)/[\w/.-]*\w\.(?:py|sh))\b", doc.read_text(encoding="utf-8")))):
                with self.subTest(doc=doc.name, name=name):
                    self.assertTrue((ROOT / name).is_file())
        for path in [*ROOT.glob("tools/*"), *ROOT.glob("tests/**/*")]:
            if path.is_file() and path.read_bytes()[:2] == b"#!":
                with self.subTest(path=path.name):
                    self.assertTrue(os.access(path, os.X_OK), "tem #! e não pode ser executado")


if __name__ == "__main__":
    unittest.main()
