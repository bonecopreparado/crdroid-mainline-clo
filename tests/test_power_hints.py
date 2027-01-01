# SPDX-License-Identifier: Apache-2.0
"""Limites do perfil de dicas de CPU do r8q (grupo power-hints).

O comportamento no HintManager real está em tests/power_hints/run.sh. Aqui ficam as
regras que uma edição do arquivo não pode quebrar: nada de piso permanente, de nó com
outro dono ou de dica que o framework não pede.
"""
import json
import unittest
from pathlib import Path

PATCHES = Path(__file__).resolve().parent.parent / "patches"
NODE = "/dev/cpuctl/top-app/cpu.uclamp.min"
# Quem pede: ActivityTaskManagerService, PowerManagerService e GameManagerService.
HINTS = {"LAUNCH", "INTERACTION", "GAME_LOADING"}


def added_file(patch, path):
    """Conteúdo de um arquivo criado pelo patch."""
    block = patch.split(f"+++ b/{path}\n", 1)[1].split("\ndiff --git ", 1)[0].split("\n-- \n", 1)[0]
    return "\n".join(line[1:] for line in block.splitlines()[1:] if line.startswith("+"))


def problems(config):
    found = []
    nodes = {n["Name"]: n for n in config["Nodes"]}
    for name, node in nodes.items():
        values = [int(v) for v in node["Values"]]
        if node["Paths"] != [NODE]:
            found.append(f"{name}: nó com outro dono ou não conferido: {node['Paths']}")
        if values[node["DefaultIndex"]] != 0 or not node["ResetOnInit"]:
            found.append(f"{name}: não volta a zero")
        if values != sorted(values, reverse=True):
            found.append(f"{name}: o HintManager dá prioridade ao primeiro valor, que precisa ser o maior")
        if max(values) > 60:
            found.append(f"{name}: piso acima de 60%")
    for action in config["Actions"]:
        hint = action["PowerHint"]
        if hint not in HINTS:
            found.append(f"{hint}: o framework não pede esta dica")
        if not 0 < action["Duration"] <= 5000:
            found.append(f"{hint}: sem prazo ou longa demais")
        if not action.get("EnableProperty", "").startswith("vendor.powerhal.r8q."):
            found.append(f"{hint}: sem chave para comparar")
        if action["Value"] not in nodes[action["Node"]]["Values"]:
            found.append(f"{hint}: valor que o nó não lista")
    return found


class PowerHints(unittest.TestCase):
    def setUp(self):
        series = json.loads((PATCHES / "series.json").read_text())
        self.files = [
            PATCHES / p["path"] / e["file"] for p in series["projects"] for e in p["patches"] if e["group"] == "power-hints"
        ]
        self.config = json.loads(added_file(self.files[0].read_text(), "configs/power/powerhint.json"))

    def test_perfil(self):
        self.assertEqual(len(self.files), 1)
        self.assertEqual(problems(self.config), [])
        self.assertEqual({a["PowerHint"] for a in self.config["Actions"]}, HINTS)

    def test_negativos(self):
        def change(edit):
            config = json.loads(json.dumps(self.config))
            edit(config)
            return " ".join(problems(config))

        for edit, message in (
            (lambda c: c["Actions"][0].update(Duration=0), "sem prazo"),
            (lambda c: c["Actions"][0].update(PowerHint="SUSTAINED_PERFORMANCE"), "não pede"),
            (lambda c: c["Actions"][1].pop("EnableProperty"), "sem chave"),
            (lambda c: c["Actions"][1].update(Value="45"), "não lista"),
            (lambda c: c["Nodes"][0].update(Paths=["/sys/class/devfreq/3d00000.gpu/min_freq"]), "outro dono"),
            (lambda c: c["Nodes"][0].update(DefaultIndex=1), "não volta a zero"),
            (lambda c: c["Nodes"][0].update(Values=["30", "60", "0"]), "precisa ser o maior"),
            (lambda c: c["Nodes"][0].update(Values=["100", "60", "30", "0"], DefaultIndex=3), "acima de 60%"),
        ):
            with self.subTest(message):
                self.assertIn(message, change(edit))


if __name__ == "__main__":
    unittest.main()
