# SPDX-License-Identifier: Apache-2.0
"""Dados da matriz de HALs, tabelas da documentação e leitura da build e da coleta."""

import copy
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_hals  # noqa: E402


def apex(path, name):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("apex_manifest.pb", b"\n" + bytes([len(name)]) + name.encode() + b"\x10\x01")


class Data(unittest.TestCase):
    def setUp(self):
        self.data = check_hals.load()

    def row(self, hal):
        return next(r for r in self.data["hals"] if r["hal"] == hal)

    def test_data_is_sound(self):
        self.assertEqual(check_hals.problems(self.data), [])

    def test_two_owners_are_refused(self):
        second = copy.deepcopy(self.row("Bluetooth")) | {"packages": ["outro"], "service": "outro"}
        self.data["hals"].append(second)
        self.assertEqual(check_hals.problems(self.data), ["a interface android.hardware.bluetooth.IBluetoothHci/default tem mais de um dono"])

    def test_unknown_source_and_missing_field_are_refused(self):
        self.row("USB")["source"] = "hardware/inventado"
        del self.row("NFC")["label"]
        found = check_hals.problems(self.data)
        self.assertEqual(found, ["NFC: falta label", "USB: hardware/inventado não está no recorte ou não tem licença"])

    def test_document_has_the_tables(self):
        self.assertIn(check_hals.tables(self.data).strip(), (ROOT / "docs/hal-matrix.md").read_text(encoding="utf-8"))

    def test_group_replaces_the_power_hal(self):
        power = next(r for r in check_hals.load(["power-hints"])["hals"] if r["hal"] == "Energia")
        self.assertEqual(power["packages"], ["android.hardware.power-service.lineage-libperfmgr"])
        self.assertEqual(power["file"], "/vendor/bin/hw/android.hardware.power-service.lineage-libperfmgr")


class Output(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.data = check_hals.load()
        self.data["hals"] = [r for r in self.data["hals"] if r["hal"] in ("Bluetooth", "Sensores", "EGL, GLES e Vulkan", "Medição de energia")]
        (self.out / "vendor/lib64/egl").mkdir(parents=True)
        (self.out / "vendor/lib64/hw").mkdir()
        (self.out / "vendor/bin/hw").mkdir(parents=True)
        self.files = ["vendor/lib64/libgallium_dri.so", "vendor/lib64/egl/libEGL_mesa.so", "vendor/lib64/hw/vulkan.freedreno.so", "vendor/bin/hw/android.hardware.bluetooth-service.default"]
        for name in self.files:
            (self.out / name).touch()
        apex(self.out / "vendor/apex/com.android.hardware.sensors.mainline.apex", "com.android.hardware.sensors")
        self.files.append("vendor/apex/com.android.hardware.sensors.mainline.apex")
        self.write(self.files)
        packages = [p for r in self.data["hals"] for p in r["packages"]]
        (self.out / "module-info.json").write_text(json.dumps({p: {} for p in packages}))

    def write(self, files):
        (self.out / "installed-files-vendor.txt").write_text("".join(f"{123:12}  /{f}\n" for f in files))

    def test_complete_build(self):
        states, twice = check_hals.built(self.data, self.out)
        self.assertEqual(states, dict.fromkeys(("EGL, GLES e Vulkan", "Sensores", "Bluetooth"), {"compilado": True, "empacotado": True}))
        self.assertEqual(twice, {})

    def test_built_is_not_packaged(self):
        self.write(self.files[:-2])
        states, _ = check_hals.built(self.data, self.out)
        self.assertEqual(states["Bluetooth"], {"compilado": True, "empacotado": False})
        self.assertEqual(states["Sensores"], {"compilado": True, "empacotado": False})

    def test_missing_library(self):
        (self.out / self.files[2]).unlink()
        self.assertEqual(check_hals.built(self.data, self.out)[0]["EGL, GLES e Vulkan"], {"compilado": False, "empacotado": False})

    def test_two_apexes_for_one_folder(self):
        apex(self.out / "vendor/apex/outro.apex", "com.android.hardware.sensors")
        self.assertEqual(list(check_hals.built(self.data, self.out)[1]), ["com.android.hardware.sensors"])


class Phone(unittest.TestCase):
    def test_states(self):
        data = check_hals.load()
        rows = [r for r in data["hals"] if r["packages"] and r["interfaces"] and not r.get("on_demand")]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            names = [s for r in rows for s in check_hals.services(r) if not s.startswith("android.hardware.nfc")]
            (folder / "servicos.txt").write_text(f"Found {len(names)} services:\n" + "".join(f"{i}\t{n}: [{n.partition('/')[0]}]\n" for i, n in enumerate(names)))
            state = lambda r: "restarting" if r["hal"] == "Digital" else "running"  # noqa: E731
            (folder / "init.txt").write_text("".join(f"[init.svc.{r['service']}]: [{state(r)}]\n" for r in data["hals"] if r["service"]))
            states = check_hals.running(data, folder)
        self.assertEqual(states["NFC"], {"rodando": True, "registrado": False})
        self.assertEqual(states["Digital"], {"rodando": False, "registrado": True})
        self.assertEqual({hal for hal, s in states.items() if not all(s.values())}, {"NFC", "Digital"})
        self.assertNotIn("Wi-Fi", states)


if __name__ == "__main__":
    unittest.main()
