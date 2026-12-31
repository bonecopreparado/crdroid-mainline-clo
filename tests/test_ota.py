# SPDX-License-Identifier: Apache-2.0
"""tools/check_ota.py contra o script que o gerador real do crDroid escreveu.

tests/data/updater-script saiu de tests/ota/make_ota.py. Os hashes das imagens são
trocados pelos das imagens montadas aqui.
"""
import contextlib
import hashlib
import io
import json
import re
import ssl
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import check_ota  # noqa: E402
import fixtures  # noqa: E402

SOURCES = json.loads((ROOT / "research/r8q-sources.json").read_text(encoding="utf-8"))
HELPER = b"#!/system/bin/sh\n# script de teste\n"


def package():
    files = {"boot.img": fixtures.boot(), "dtbo.img": fixtures.dtbo(fixtures.overlay_tree()), "recovery.img": fixtures.boot()}
    script = (ROOT / "tests/data/updater-script").read_text(encoding="utf-8")
    for name in ("boot", "dtbo"):
        data = files[f"{name}.img"]
        script = re.sub(rf'("verify", "{name}"), "\d+", "[0-9a-f]+"',
                        rf'\1, "{len(data) // 4096}", "{hashlib.sha256(data).hexdigest()}"', script)  # fmt: skip
    ops = ["# comentário", "remove_all_groups", "add_group qti_dynamic_partitions 10288627712"]
    for name in SOURCES["partitions"]["logical"]:
        ops += [f"add {name} qti_dynamic_partitions", f"resize {name} 65536"]
        files |= {f"{name}.new.dat.br": b"", f"{name}.patch.dat": b"", f"{name}.transfer.list": b"4\n24\n0\n0\nerase 2,0,24\nnew 2,0,24\n"}
    files |= {n: HELPER for n in SOURCES["installer"]["files"]}
    files |= {
        "dynamic_partitions_op_list": "\n".join(ops).encode(), "unsparse_super_empty.img": fixtures.super_empty(),
        "META-INF/com/android/metadata": b"ota-type=BLOCK\npre-device=r8q\n", "META-INF/com/google/android/update-binary": b"\x7fELF",
        check_ota.SCRIPT: script.encode(),
    }  # fmt: skip
    return files


def write(target, files):
    with zipfile.ZipFile(target, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)


class Ota(unittest.TestCase):
    def setUp(self):
        self.files = package()
        self.sources = json.loads(json.dumps(SOURCES))
        for f in self.sources["installer"]["files"].values():
            f["sha256"] = hashlib.sha256(HELPER).hexdigest()

    def lines(self, kind, files):
        raw, out, rep = io.BytesIO(), io.StringIO(), check_ota.Report()
        write(raw, files)
        with contextlib.redirect_stdout(out), zipfile.ZipFile(raw) as z:
            check_ota.check(z, self.sources, rep)
        text = out.getvalue()
        self.assertEqual(rep.failed > 0, "FALHA" in text)
        return [line[6:] for line in text.splitlines() if line.startswith(kind)]

    def failures(self, files):
        return self.lines("FALHA", files)

    def refuse(self, text, **files):
        """Troca arquivos do pacote bom e exige a falha. `None` apaga o arquivo."""
        with self.subTest(text):
            changed = {**self.files, **{SHORT.get(k, k): v for k, v in files.items()}}
            lines = self.failures({k: v for k, v in changed.items() if v is not None})
            self.assertTrue(any(text in line for line in lines), lines)

    def script(self, old, new, count=-1):
        text = self.files[check_ota.SCRIPT].decode()
        self.assertIn(old, text)
        return text.replace(old, new, count).encode()

    def after(self, line):
        """O script bom com uma linha a mais no fim."""
        return self.files[check_ota.SCRIPT] + line.encode() + b"\n"

    def test_pacote_bom(self):
        self.assertEqual(self.failures(self.files), [])
        self.assertEqual(self.failures({k: v for k, v in self.files.items() if k != "unsparse_super_empty.img"}), [])

    def test_assinatura(self):
        """A ROM diz release-keys em toda build. O aviso tem que vir do certificado."""
        key = b"certificado de mentira"
        signed = {**self.files, check_ota.CERT: ssl.DER_cert_to_PEM_cert(key).encode()}
        self.assertEqual(self.lines("AVISO", self.files), ["a OTA não está assinada"])
        self.assertEqual(self.lines("AVISO", signed), [])
        with mock.patch.object(check_ota, "TESTKEY", hashlib.sha256(key).hexdigest()):
            self.assertIn("chave de teste pública", self.lines("AVISO", signed)[0])
            self.assertEqual(self.failures(signed), [])

    def test_escreve_onde_nao_deve(self):
        for name in ("efs", "sec_efs", "persist", "modem", "xbl", "recovery", "vbmeta", "userdata"):
            self.refuse("só grava direto em dtbo e boot", script=self.after(f'package_extract_file("boot.img", "/dev/block/by-name/{name}");'))
        self.refuse("só grava direto em dtbo e boot", script=self.after('package_extract_file("boot.img", "/dev/block/sda1");'))
        self.refuse("as partições lógicas são as sete", script=self.after('map_partition("vendor_boot");'))

    def test_comando_nao_revisado(self):
        self.refuse("comandos revisados: format", script=self.after('format("ext4", "EMMC", "x", "0", "/data");'))
        self.refuse("comandos revisados: write_value", script=self.after('write_value("1", "/sys/x");'))
        self.refuse("não apaga dados do usuário: /data/data", script=self.after('delete_recursive("/data/data");'))
        self.refuse("só executa o instalador auxiliar", script=self.after('run_program("/sbin/sh", "-c", "dd if=/dev/zero of=/x");'))
        self.refuse("só executa o instalador auxiliar", script=self.after('run_program("/sbin/dd", "if=x");'))

    def test_outro_aparelho(self):
        self.refuse("falta a checagem do aparelho", script=self.script('getprop("ro.product.device") == "r8q"', 'getprop("ro.product.device") == "r8s"'))
        self.refuse("o metadata pede o r8q: r8s", metadata=b"pre-device=r8s\n")

    def test_ordem(self):
        text = self.files[check_ota.SCRIPT].decode()
        boot = next(line for line in text.splitlines() if '"/dev/block/by-name/boot"' in line) + "\n"
        prepare = next(line for line in text.splitlines() if '"prepare"' in line) + "\n"
        table = next(line for line in text.splitlines() if "update_dynamic_partitions(" in line) + "\n"
        self.refuse("a gravação do boot fora de ordem", script=(boot + text.replace(boot, "")).encode())
        self.refuse("o preparo fora de ordem", script=(prepare + text.replace(prepare, "")).encode())
        self.refuse("falta o preparo", script=text.replace(prepare, "").encode())
        self.refuse("as sete imagens fora de ordem", script=(text.replace(table, "") + table).encode())
        self.refuse("6 imagens lógicas gravadas", script=self.script('block_image_update(map_partition("odm")', 'map_partition("odm") || ("x"'))

    def test_shell_unico(self):
        """O instalador precisa funcionar nos recoveries que só têm um dos dois shells."""
        self.refuse("falta o preparo", script=self.script('run_program("/sbin/sh", "/tmp/r8q-install.sh", "prepare"', 'run_program("/system/bin/sh", "/tmp/r8q-install.sh", "prepare"'))

    def test_hashes(self):
        boot = hashlib.sha256(self.files["boot.img"]).hexdigest()
        self.refuse("é o do boot.img do ZIP", script=self.script(boot, "0" * 64))
        self.refuse("é o do dtbo.img do ZIP", **{"dtbo.img": self.files["dtbo.img"] + bytes(4096)})
        for name in SOURCES["installer"]["files"]:
            self.refuse(f"são os que foram revisados: {name}", **{name: HELPER + b"rm -rf /efs\n"})
        self.refuse("são os que foram revisados: r8q-install.sh", **{"r8q-install.sh": None})

    def test_incremental(self):
        self.refuse("não incremental", metadata=b"pre-device=r8q\npre-build=samsung/x\n")
        self.refuse("não incremental: vendor.patch.dat", **{"vendor.patch.dat": b"BSDIFF40"})
        self.refuse("gravadas inteiras: vendor", **{"vendor.transfer.list": b"4\n24\n0\n0\nmove aa 2,0,24 24 2,0,24\n"})
        self.refuse("gravadas inteiras: odm: ausente", **{"odm.transfer.list": None})

    def test_arquivo_estranho(self):
        for name in ("firmware-update/xbl.elf", "NON-HLOS.bin", "vbmeta.img", "vendor_boot.img", "RADIO/modem.bin"):
            self.refuse(f"arquivos esperados no ZIP: {name}", **{name: b"x"})

    def test_tabela_logica(self):
        ops = self.files["dynamic_partitions_op_list"]
        big = ops.replace(b"resize system 65536", b"resize system 10288627712")
        self.refuse("cabem no grupo", dynamic_partitions_op_list=big)
        self.refuse("cabem no grupo", dynamic_partitions_op_list=ops.replace(b"resize odm 65536\n", b""))
        self.refuse("um grupo do tamanho certo", dynamic_partitions_op_list=ops.replace(b"10288627712", b"4294967296"))
        self.refuse("um grupo do tamanho certo", dynamic_partitions_op_list=ops.replace(b"remove_all_groups\n", b""))
        self.refuse("tabela vazia que será gravada", **{"unsparse_super_empty.img": fixtures.super_empty(size=9126805504, group=9122611200)})
        self.refuse("tabela vazia que será gravada", **{"unsparse_super_empty.img": fixtures.super_empty(names=["system", "vendor"])})
        self.refuse("tabela vazia que será gravada", **{"unsparse_super_empty.img": b"x" * 9000})

    def test_imagem_ruim(self):
        for data in (fixtures.boot(version=3), fixtures.boot(tree={**fixtures.dtb_tree(), "compatible": fixtures.text("samsung,r8s")})):
            self.refuse("passam em check_boot", **{"boot.img": data})

    def test_programa(self):
        with tempfile.TemporaryDirectory(prefix="r8q-ota-") as tmp:
            good, bad, sources = (Path(tmp) / n for n in ("boa.zip", "ruim.zip", "fontes.json"))
            write(good, self.files)
            bad.write_bytes(b"isto nao e um zip")
            sources.write_text(json.dumps(self.sources), encoding="utf-8")
            run = lambda *a: subprocess.run([sys.executable, "-B", str(ROOT / "tools/check_ota.py"), *map(str, a)], capture_output=True)  # noqa: E731
            r = run(good, "--sources", sources)
            self.assertEqual(r.returncode, 0, r.stdout.decode())
            self.assertEqual(run(good).returncode, 1)  # o script de teste não é o revisado
            self.assertEqual(run(bad).returncode, 2)
            self.assertEqual(run(Path(tmp) / "nada.zip").returncode, 2)


SHORT = {"script": check_ota.SCRIPT, "metadata": "META-INF/com/android/metadata"}


if __name__ == "__main__":
    unittest.main()
