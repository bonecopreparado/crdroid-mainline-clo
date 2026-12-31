# SPDX-License-Identifier: Apache-2.0
"""tools/kernel_config.py: política e explicação dos fragmentos."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import kernel_config  # noqa: E402

POLICY = json.loads((ROOT / "research/kernel-policy.json").read_text(encoding="utf-8"))


def config(rules, **change):
    values = {k: r["allowed"][0] for k, r in rules.items()} | change
    return "".join(f"# CONFIG_{k} is not set\n" if v == "n" else f"CONFIG_{k}={v}\n" for k, v in values.items())


class Policy(unittest.TestCase):
    def run_tool(self, text, *args):
        with tempfile.NamedTemporaryFile("w", suffix=".config") as f:
            f.write(text)
            f.flush()
            r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/kernel_config.py"), "check", "--config", f.name, *args],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode()

    def test_configuracao_boa(self):
        self.assertEqual(self.run_tool(config(POLICY["symbols"]))[0], 0)

    def test_cada_regra_reprova_sozinha(self):
        for name, rule in POLICY["symbols"].items():
            if rule.get("level") == "warn":
                continue
            with self.subTest(name):
                wrong = "n" if "n" not in rule["allowed"] else "y"
                code, out = self.run_tool(config(POLICY["symbols"], **{name: wrong}))
                self.assertEqual(code, 1)
                self.assertIn(f"CONFIG_{name}={wrong}", out)

    def test_laboratorio_e_variante_propria(self):
        lab = config(POLICY["symbols"] | POLICY["variants"]["lab"])
        self.assertEqual(self.run_tool(lab, "--variant", "lab")[0], 0)
        self.assertEqual(self.run_tool(lab)[0], 1)
        self.assertEqual(self.run_tool(config(POLICY["symbols"]), "--variant", "lab")[0], 1)
        self.assertNotEqual(self.run_tool(lab, "--variant", "nenhuma")[0], 0)

    def test_toda_regra_tem_motivo(self):
        for rules in (POLICY["symbols"], *POLICY["variants"].values()):
            for name, rule in rules.items():
                self.assertTrue(rule["why"].strip() and rule["allowed"], name)


class Explain(unittest.TestCase):
    def test_classifica_cada_pedido(self):
        symbols = {"BOM": False, "ANTIGO": True, "SEM_DEP": False, "DESFEITO": False}
        history = [
            ("defconfig", {}, {"BOM": "n"}),
            ("a", {"BOM": "y", "ANTIGO": "y", "SEM_DEP": "y", "DESFEITO": "y", "SUMIU": "y"}, {"BOM": "y", "DESFEITO": "y"}),
            ("b", {"DESFEITO": "n"}, {"BOM": "y"}),
        ]
        rows = {(r["fragment"], r["symbol"]): r for r in kernel_config.explain(history, symbols)}
        status = {k[1]: r["status"] for k, r in rows.items() if k[0] == "a"}
        self.assertEqual(status, {"BOM": "aplicado", "ANTIGO": "transitional", "SEM_DEP": "recusado", "DESFEITO": "sobreposto", "SUMIU": "inexistente"})
        self.assertEqual(rows["a", "DESFEITO"]["changed_by"], "b")

    def test_le_os_fragmentos_do_boardconfig(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "BoardConfig.mk").write_text(
                "TARGET_KERNEL_CONFIG := defconfig\nTARGET_KERNEL_CONFIG_EXT := \\\n    $(DEVICE_PATH)/a.config \\\n    kernel/configs/b.config\n"
                "ifeq ($(R8Q_LAB_BUILD),true)\nTARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/lab.config\nendif\n"
            )
            self.assertEqual(kernel_config.board_fragments(d), (["defconfig"], ["$(DEVICE_PATH)/a.config", "kernel/configs/b.config"]))


if __name__ == "__main__":
    unittest.main()
