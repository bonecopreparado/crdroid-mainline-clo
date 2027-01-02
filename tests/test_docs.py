# SPDX-License-Identifier: Apache-2.0
"""A documentação não pode divergir da série de patches nem apontar para arquivo que não existe."""
import collections
import csv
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

    def test_links_para_secoes_existem(self):
        def anchors(doc):
            text = re.sub(r"^```.*?^```", "", doc.read_text(encoding="utf-8"), flags=re.M | re.S)
            return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in re.findall(r"^#+ (.+)$", text, re.M)}

        for doc in [*ROOT.glob("*.md"), *ROOT.glob("docs/**/*.md"), *ROOT.glob("research/*.md")]:
            for link, section in re.findall(r"\]\((?!https?://)([^)#\s]*)#([^)]+)\)", doc.read_text(encoding="utf-8")):
                with self.subTest(doc=doc.name, link=f"{link}#{section}"):
                    self.assertIn(section, anchors(doc.parent / link if link else doc))

    def test_status_cita_as_bases_da_serie(self):
        text = (ROOT / "docs/status.md").read_text(encoding="utf-8")
        series = json.loads((ROOT / "patches/series.json").read_text(encoding="utf-8"))
        rows = dict(re.findall(r"^\| `([\w/-]+)` \| `[\w./-]+` \| (`[0-9a-f]{12}` \| \d+) \|$", text, re.M))
        self.assertEqual(rows, {p["path"]: f"`{p['base'][:12]}` | {len(p['patches'])}" for p in series["projects"]})
        self.assertIn(f"Os {sum(len(p['patches']) for p in series['projects'])} patches", text)

    def test_lista_de_commits_do_kernel(self):
        """O CSV cobre o fork inteiro, e cada série aparece no documento com a contagem certa."""
        kernel = json.loads((ROOT / "research/r8q-sources.json").read_text(encoding="utf-8"))["kernel"]
        with open(ROOT / "research/kernel-7.4-commits.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([int(row["n"]) for row in rows], list(range(1, kernel["commits"] + 1)))
        shas = {row["sha"] for row in rows}
        self.assertEqual(len(shas), kernel["commits"])
        self.assertEqual(rows[-1]["sha"], kernel["tip"])

        text = (ROOT / "docs/kernel-7.4.md").read_text(encoding="utf-8")
        stated = {name: int(n) for name, n in re.findall(r"^#### ([\w-]+) \((\d+) commits?\)$", text, re.M)}
        self.assertEqual(stated, collections.Counter(row["series"] for row in rows))
        self.assertEqual(set(re.findall(r"mainline/linux/-/commit/([0-9a-f]+)", text)) - shas, set())

    def test_comandos_citados_existem(self):
        """Todo tools/... e tests/... citado na documentação existe, e o que é programa pode ser executado."""
        texts = [*ROOT.glob("*.md"), *ROOT.glob("docs/**/*.md"), *ROOT.glob("tools/*"), *ROOT.glob("tests/**/*.sh")]
        for doc in texts:
            if not doc.is_file():
                continue
            # A main leva a página da branch de trabalho. Os comandos dela são conferidos lá, onde o guia existe.
            if "/blob/perf/7.4-integration/docs/ESTADO.md" in doc.read_text(encoding="utf-8") and not (ROOT / "docs/ESTADO.md").exists():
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
