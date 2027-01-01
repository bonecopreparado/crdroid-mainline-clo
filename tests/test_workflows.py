# SPDX-License-Identifier: Apache-2.0
"""Regras de segurança dos workflows que o actionlint não cobra."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github/workflows").glob("*.yml"))}


def problems(text):
    out = []
    for use in re.findall(r"uses:\s*(.+)", text):
        if not re.fullmatch(r"[\w-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", use.strip()):
            out.append(f"action sem SHA e versão: {use}")
    if len(re.findall(r"uses: actions/checkout@.*\n\s+with:\n\s+persist-credentials: false\n", text)) != len(re.findall("uses: actions/checkout@", text)):
        out.append("checkout guarda a credencial")
    if re.search(r"^\s+pull_request_target\b|^\s+workflow_run\b", text, re.M):
        out.append("gatilho que roda PR com privilégio")
    if not re.search(r"^permissions:\n  contents: read\n(?! )", text, re.M) or re.search(r": write\b|write-all", text):
        out.append("permissões além de ler o repositório")
    if not re.search(r"^concurrency:\n  group: ", text, re.M):
        out.append("sem concorrência definida")
    if len(re.findall(r"^    runs-on:", text, re.M)) != len(re.findall(r"^    timeout-minutes:", text, re.M)):
        out.append("job sem timeout")
    if re.search(r"\bsecrets\b", re.sub(r"#.*", "", text)):
        out.append("usa segredo")
    for indent, body in re.findall(r"^( +)(?:- )?run: \|\n((?:\1 .*\n|\n)+)", text, re.M):
        if "${{" in body:
            out.append("expressão do Actions dentro de um shell")
    if re.search(r"run: [^|\n].*\$\{\{", text):
        out.append("expressão do Actions dentro de um shell")
    if "self-hosted" in text:
        on = re.search(r"^on:\n((?: .*\n)+)", text, re.M)[1]
        if re.findall(r"^  (\w+):", on, re.M) != ["workflow_dispatch"]:
            out.append("runner próprio aceita outro gatilho")
        if "if: github.ref_protected && " not in text or not re.search(r"^    environment: ", text, re.M):
            out.append("runner próprio sem branch protegida e aprovação")
        if re.search(r"^        type: string", text, re.M):
            out.append("runner próprio aceita texto livre")
    return out


class Workflows(unittest.TestCase):
    def test_reais(self):
        self.assertEqual(set(FILES), {"build.yml", "check.yml", "remotes.yml"})
        for name, text in FILES.items():
            with self.subTest(name):
                self.assertEqual(problems(text), [])

    def test_groups_da_serie(self):
        """Cada grupo opcional da série tem o próprio botão."""
        import json
        groups = json.loads((ROOT / "patches/series.json").read_text(encoding="utf-8"))["groups"]
        for group in set(groups) - {"base"}:
            self.assertIn(f"groups+=({group})", FILES["build.yml"])

    def test_defeitos(self):
        check, build = FILES["check.yml"], FILES["build.yml"]
        for text, source, old, new in (
            ("action sem SHA", check, "@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1", "@v7"),
            ("action sem SHA", check, " # v7.0.1", ""),
            ("guarda a credencial", check, "persist-credentials: false", "fetch-depth: 0"),
            ("roda PR com privilégio", check, "  pull_request:", "  pull_request_target:"),
            ("permissões além", check, "contents: read", "contents: write"),
            ("permissões além", check, "  contents: read\n", "  contents: read\n  packages: write\n"),
            ("sem concorrência", check, "concurrency:", "x-concurrency:"),
            ("job sem timeout", check, "    timeout-minutes: 10\n", ""),
            ("usa segredo", check, "HOME=\"$HOME\"", "TOKEN=${{ secrets.TOKEN }}"),
            ("dentro de um shell", check, "HOME=\"$HOME\"", "REF=${{ github.head_ref }}"),
            ("dentro de um shell", build, "run: python3 tests/run.py", "run: python3 tests/run.py ${{ inputs.variant }}"),
            ("aceita outro gatilho", build, "  workflow_dispatch:", "  pull_request:\n  workflow_dispatch:"),
            ("branch protegida e aprovação", build, "github.ref_protected", "true"),
            ("branch protegida e aprovação", build, "    environment: r8q-build\n", ""),
            ("texto livre", build, "        type: boolean", "        type: string"),
        ):  # fmt: skip
            with self.subTest(f"{text}: {new[:40]}"):
                self.assertIn(old, source)
                self.assertTrue(any(text in p for p in problems(source.replace(old, new, 1))), problems(source.replace(old, new, 1)))


if __name__ == "__main__":
    unittest.main()
