# SPDX-License-Identifier: Apache-2.0
"""tools/build_rom.sh com um repo e um envsetup de mentira.

Confere a ordem das etapas, onde ele para e o que ele se recusa a fazer. Não prova
que a ROM compila.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ["check_sources", "patches", "kernel_config", "check_modules", "check_boot", "check_super", "check_hals", "check_ota", "check_sepolicy"]
STUB = '''import os, sys
name = os.path.basename(sys.argv[0])[:-3]
if name == "patches" and sys.argv[1] in ("id", "groups"):  # só respondem, não fazem nada
    given = [b for a, b in zip(sys.argv, sys.argv[1:]) if a == "--group"] + ["udfps"] * ("performance" in sys.argv)
    if "nenhum" in given:
        sys.exit("ERRO  grupo desconhecido: nenhum")
    print(" ".join(given) if sys.argv[1] == "groups" else "0123456789ab")
    sys.exit()
open(os.environ["LOG"], "a").write(" ".join([name, *sys.argv[1:]]) + "\\n")
print(f"{name} rodou")
sys.exit(name + " " + sys.argv[1] in os.environ.get("FAIL", "").split(",") or name in os.environ.get("FAIL", "").split(","))
'''
REPO = '''#!/bin/bash
set -e
echo "repo $*" >>"$LOG"
case "$1" in
init)
    [ ! -d .repo ] || exit 0
    git init -q .repo/manifests
    git -C .repo/manifests -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m t
    ;;
manifest) while [ $# -gt 0 ]; do [ "$1" != -o ] || echo "<manifest/>" >"$2"; shift; done ;;
sync)
    mkdir -p build/soong system/sepolicy/flagging kernel/mainline/sm8250/.git
    cp "$FAKES/envsetup.sh" build/envsetup.sh
    cp "$FAKES/soong_ui.bash" build/soong/soong_ui.bash
    echo '"RELEASE_B", "RELEASE_A"' >system/sepolicy/flagging/Android.bp
    ;;
esac
'''
ENVSETUP = '''export OUT=$PWD/$OUT_DIR/target/product/r8q
false  # o envsetup de verdade tem comandos que falham
breakfast() { echo "breakfast $* dryrun=$ROOMSERVICE_DRYRUN lab=$R8Q_LAB_BUILD number=$BUILD_NUMBER user=$BUILD_USERNAME out=$OUT_DIR set=$(cat "$OUT_DIR/.r8q")${WITH_ADB_INSECURE:+ insecure}" >>"$LOG"; BUILT=$2; }
get_build_var() {
    case $1 in
    TARGET_PRODUCT) echo "${PRODUCT:-lineage_r8q}" ;;
    TARGET_DEVICE) echo r8q ;;
    TARGET_KERNEL_SOURCE) echo kernel/mainline/sm8250 ;;
    BOARD_BOOT_HEADER_VERSION) echo 2 ;;
    TARGET_BUILD_VARIANT) echo "$BUILT" ;;
    BOARD_VENDOR_KERNEL_MODULES_LOAD) echo a.ko b.ko ;;
    esac
}
m() { echo "m $*" >>"$LOG"; }
mka() {
    echo "mka $*" >>"$LOG"
    local k=$OUT/obj/KERNEL_OBJ
    mkdir -p "$k/arch/arm64/boot" "$k/include/config" "$OUT/obj/PACKAGING/kernel_modules_intermediates/lib/modules/7.4.0-teste" "$OUT/vendor/etc"
    echo 7.4.0-teste >"$k/include/config/kernel.release"
    printf 'CONFIG_CC_VERSION_TEXT="clang"\\n' >"$k/.config"
    printf 'Linux version 7.4.0-teste (x)\\n' >"$k/arch/arm64/boot/Image"
    echo simbolos | tee "$k/vmlinux" >"$k/System.map"
    echo licenca >"$OUT/vendor/etc/NOTICE.xml.gz"
    echo imagem | tee "$OUT/boot.img" >"$OUT/crDroidAndroid-17.0-20261231-r8q-v13.2.zip"
    echo "erro em $PWD/x e $HOME/y, senha: password=abcdef123" >"$OUT_DIR/error.log"
}
'''

SOONG_UI = '#!/bin/sh\necho "soong_ui" $2 >>"$LOG"\n'


class BuildRom(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-rom-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.kit, self.ws, self.log = self.top / "kit", self.top / "ws", self.top / "log"
        fakes = self.top / "bin"
        for d in (fakes, self.kit / "tools", self.kit / "manifests/lock", self.kit / "patches", self.kit / "research"):
            d.mkdir(parents=True)
        shutil.copy(ROOT / "tools/build_rom.sh", self.kit / "tools")
        shutil.copy(ROOT / "tools/redact.py", self.kit / "tools")
        shutil.copy(ROOT / "research/r8q-sources.json", self.kit / "research")
        for name in TOOLS:
            (self.kit / f"tools/{name}.py").write_text(STUB)
        (self.kit / "manifests/lock/recorte.xml").write_text("<manifest/>")
        (self.kit / "manifests/r8q-mainline.xml").write_text("<manifest><!-- r8q --></manifest>")
        (self.kit / "patches/a.patch").write_text("x")
        (self.kit / "patches/series.json").write_text(json.dumps({"projects": [{"path": "kernel/mainline/sm8250"}, {"path": "external/mesa"}]}))
        present = dict.fromkeys(["git-lfs", "curl", "zip", "unzip", "m4", "make", "cc", "flex", "bison"], "#!/bin/sh\n")
        for name, text in {"repo": REPO, "envsetup.sh": ENVSETUP, "soong_ui.bash": SOONG_UI, **present}.items():
            (fakes / name).write_text(text)
            (fakes / name).chmod(0o755)
        self.env = {
            "PATH": f"{fakes}:{os.environ['PATH']}", "HOME": str(self.top / "casa"), "LOG": str(self.log), "FAKES": str(fakes),
            "R8Q_MIN_RAM_GB": "0", "R8Q_MIN_DISK_GB": "0", "LC_ALL": "C.UTF-8",
        }  # fmt: skip
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "t"]):
            subprocess.run(["git", *args], cwd=self.kit, check=True, env=self.env)

    def run_it(self, *stages, ws=None, **env):
        self.log.write_text("")
        r = subprocess.run([str(self.kit / "tools/build_rom.sh"), str(ws or self.ws), *stages], env={**self.env, **env},
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
        return r.returncode, r.stdout.decode(), self.log.read_text().splitlines()

    def refuse(self, text, *stages, **env):
        code, out, log = self.run_it(*stages, **env)
        self.assertNotEqual(code, 0, out)
        self.assertIn(text, out)
        return log

    def test_tudo(self):
        code, out, log = self.run_it()
        self.assertEqual(code, 0, out)
        steps = [" ".join(line.split()[:2]) for line in log]
        self.assertEqual(steps, [
            "repo init", "repo init", "repo manifest", "check_sources --planned", "repo sync", "repo manifest", "check_sources --effective",
            "patches apply", "patches status", "breakfast r8q", "soong_ui --vars=BOARD_VENDOR_SEPOLICY_DIRS", "check_sepolicy --workspace", "m nothing", "breakfast r8q", "m kernel", "m bootimage", "breakfast r8q", "mka bacon",
            "breakfast r8q", "kernel_config check", "check_modules --modules", "check_boot --boot", "check_super --dir", "check_hals --out", "check_ota " + log[-3].split()[1],
            "breakfast r8q", "patches status"])  # fmt: skip
        self.assertEqual(log[1], "repo init -m recorte.xml")
        self.assertEqual(log[4], "repo sync -c -j4 --no-tags --no-clone-bundle --fail-fast")
        self.assertNotRegex(" ".join(log), "force|no-repo-verify")
        self.assertRegex(log[9], r"breakfast r8q userdebug dryrun=true lab= number=r8q\.[0-9a-f]{12}\.0123456789ab user=r8q out=out set=userdebug-reference-0123456789ab$")
        self.assertTrue(log[10].endswith(" TARGET_RESTRICTS_ASHMEM_USAGE RELEASE_A RELEASE_B"))
        self.assertTrue(log[-3].endswith("-r8q-v13.2.zip"))
        modules = next(line for line in log if line.startswith("check_modules"))
        self.assertIn("/kernel_modules_intermediates/lib/modules/7.4.0-teste --installed ", modules)
        self.assertIn("/r8q/vendor_dlkm/lib/modules --image ", modules)

        public = next(self.ws.glob("relatorios/r8q.*-userdebug-reference/publico"))
        names = {f.relative_to(public).as_posix() for f in public.rglob("*") if f.is_file()}
        self.assertEqual(names, {"manifesto.xml", "kernel.config", "series.json", "patches.sha256", "patches.txt", "imagens.sha256", "imagens.txt",
                                 "versoes.txt", "erros.txt", "licencas/vendor.xml.gz"})  # fmt: skip
        text = "".join(f.read_text() for f in public.rglob("*") if f.is_file())
        for leak in (str(self.top), "abcdef123", "simbolos"):
            self.assertNotIn(leak, text)
        self.assertIn("Linux version 7.4.0-teste", text)
        self.assertTrue((public.parent / "privado/vmlinux").exists())
        self.assertEqual(self.run_it("check", "report", R8Q_REPORT=str(self.top / "outro"))[0], 0)
        self.assertTrue((self.top / "outro/publico/versoes.txt").exists())

    def test_segunda_vez(self):
        self.assertEqual(self.run_it("host", "init", "sync")[0], 0)
        code, out, log = self.run_it("sync", "host", "init")
        self.assertEqual(code, 0, out)
        self.assertNotIn("repo init -u", " ".join(log))
        # Só o projeto que existe volta à base, e antes do sync.
        self.assertEqual([line for line in log if "revert" in line or "sync" in line][0],
                         f"patches revert --workspace {self.ws} --project kernel/mainline/sm8250")  # fmt: skip

    def test_ponta_da_branch(self):
        code, out, log = self.run_it("host", "init", R8Q_SOURCE="branch")
        self.assertEqual(code, 0, out)
        self.assertIn("AVISO o crDroid está em", out)
        self.assertEqual([line.split(" -o")[0] for line in log], ["repo init -u https://github.com/crdroidandroid/android.git -b 17.0 --git-lfs --no-clone-bundle",
                         "repo init -m default.xml", "repo manifest --no-local-manifests", "check_sources --base base.xml", "repo manifest", "check_sources --planned planned.xml"])  # fmt: skip
        mine = self.ws / ".repo/local_manifests/r8q-mainline.xml"
        self.assertEqual(mine.read_text(), (self.kit / "manifests/r8q-mainline.xml").read_text())
        mine.write_text("editado pelo usuário")
        self.refuse("já existe e é diferente", "init", R8Q_SOURCE="branch")
        self.assertEqual(mine.read_text(), "editado pelo usuário")
        self.refuse("o lock já traz os projetos do r8q", "init")

    def test_para_na_primeira_falha(self):
        log = self.refuse("a etapa init falhou", FAIL="check_sources --planned")
        self.assertNotIn("repo sync", " ".join(log))
        log = self.refuse("a etapa sync falhou", FAIL="check_sources --effective")
        self.assertNotIn("patches apply", " ".join(log))
        log = self.refuse("a etapa patch falhou", "patch", "product", FAIL="patches apply")
        self.assertEqual(len(log), 1)
        log = self.refuse("a etapa product falhou", "product", FAIL="check_sepolicy")
        self.assertRegex(log[-1], rf"^check_sepolicy --workspace {self.ws} --vars \S+$")

    def test_produto_errado(self):
        self.assertEqual(self.run_it("host", "init", "sync")[0], 0)
        log = self.refuse("FALHA TARGET_PRODUCT=lineage_r8s, esperado lineage_r8q", "product", "images", PRODUCT="lineage_r8s")
        self.assertNotIn("m nothing", log)
        self.assertNotIn("m kernel dtboimage", log)

    def test_conferencia_completa(self):
        self.assertEqual(self.run_it("host", "init", "sync", "rom")[0], 0)
        for name in ("kernel_config", "check_modules", "check_boot", "check_super", "check_hals", "check_ota"):
            log = self.refuse("a etapa check falhou", "check", "report", FAIL=name)
            self.assertEqual([line.split()[0] for line in log[1:]], ["kernel_config", "check_modules", "check_boot", "check_super", "check_hals", "check_ota"])
        next(self.ws.rglob("crDroid*.zip")).unlink()
        self.refuse("não há ZIP da ROM", "check")

    def test_variantes(self):
        self.assertEqual(self.run_it("host", "init", "sync")[0], 0)
        log = " ".join(self.run_it("product", "rom", "check", R8Q_VARIANT="lab", R8Q_GROUPS="udfps")[2])
        self.assertIn("breakfast r8q userdebug dryrun=true lab=true", log)
        self.assertIn("out=out set=lab-avulso-0123456789ab insecure", log)
        self.assertRegex(log, r"kernel_config check --config \S+ --variant lab --group udfps .* check_boot .* --lab ")
        self.assertRegex(log, r"check_hals --out \S+ --group udfps ")
        log = self.run_it("patch", "product", R8Q_VARIANT="user", R8Q_GROUPS="udfps ims", R8Q_LAB_BUILD="true")[2]
        self.assertEqual(log[0], f"patches apply --workspace {self.ws} --switch --profile reference --group udfps --group ims")
        self.assertIn("breakfast r8q user dryrun=true lab= ", log[2])

    def test_conjuntos_se_revezam_em_out(self):
        self.assertEqual(self.run_it("host", "init", "sync", "product")[0], 0)
        ref, perf = "userdebug-reference-0123456789ab", "userdebug-performance-0123456789ab"
        out = self.ws / "out"
        (out / "marca").write_text("reference")
        self.assertEqual(self.run_it("product", R8Q_PROFILE="performance")[0], 0)
        self.assertEqual((out / ".r8q").read_text().strip(), perf)
        self.assertEqual((self.ws / f"out-{ref}/marca").read_text(), "reference")
        self.assertEqual(self.run_it("product")[0], 0)
        self.assertEqual((out / "marca").read_text(), "reference")
        self.assertTrue((self.ws / f"out-{perf}").is_dir())
        self.assertFalse((self.ws / f"out-{ref}").exists())
        (self.ws / f"out-{perf}/.r8q").unlink()
        self.refuse("versão antiga", "product", R8Q_PROFILE="performance")
        self.assertEqual((out / "marca").read_text(), "reference")
        (out / ".r8q").unlink()
        self.refuse("não foi criada por este script", "product")

    def test_perfil(self):
        self.assertEqual(self.run_it("host", "init", "sync")[0], 0)
        code, out, log = self.run_it("patch", "product", "images", "rom", "check", "report", R8Q_PROFILE="performance", R8Q_BUILD_JOBS="6")
        self.assertEqual(code, 0, out)
        self.assertEqual(log[0], f"patches apply --workspace {self.ws} --switch --profile performance")
        text = " ".join(log)
        for part in ("out=out set=userdebug-performance-0123456789ab", "m -j6 nothing", "m -j6 kernel dtboimage", "mka -j6 bacon", "check_hals --out"):
            self.assertIn(part, text)
        self.assertRegex(text, r"kernel_config check --config \S+ --group udfps ")
        versions = next(self.ws.glob("relatorios/*-userdebug-performance/publico/versoes.txt")).read_text()
        self.assertIn("perfil: performance, grupos: base udfps", versions)
        self.assertIn("identidade do conjunto: 0123456789ab", versions)
        self.refuse("grupo desconhecido: nenhum", "patch", R8Q_GROUPS="nenhum")
        self.refuse("R8Q_BUILD_JOBS é um número", "patch", R8Q_BUILD_JOBS="4; reboot")

    def test_repositorio_modificado(self):
        (self.kit / "novo").write_text("x")
        self.assertRegex(" ".join(self.run_it("host", "init", "sync", "product")[2]), r"number=r8q\.[0-9a-f]{12}\.0123456789ab-modificado ")

    def test_maquina_e_diretorio(self):
        self.refuse("o mínimo é 999999", "host", R8Q_MIN_RAM_GB="999999")
        self.refuse("GB livres", "host", R8Q_MIN_DISK_GB="999999")
        self.refuse("fica dentro de outro checkout", "host", ws=self.kit / "android")
        self.ws.mkdir(exist_ok=True)
        (self.ws / "trabalho.txt").write_text("x")
        self.refuse("tem outros arquivos", "host")
        self.assertEqual((self.ws / "trabalho.txt").read_text(), "x")

    def test_argumentos(self):
        self.refuse("etapa desconhecida: flash", "flash")
        self.refuse("tem espaço", ws=self.top / "com espaço")
        self.refuse("R8Q_VARIANT é", R8Q_VARIANT="eng")
        self.refuse("R8Q_SOURCE é", R8Q_SOURCE="x")


if __name__ == "__main__":
    unittest.main()
