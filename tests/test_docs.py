# SPDX-License-Identifier: Apache-2.0
"""A documentação não pode divergir da série de patches nem apontar para arquivo que não existe."""
import json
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


if __name__ == "__main__":
    unittest.main()
