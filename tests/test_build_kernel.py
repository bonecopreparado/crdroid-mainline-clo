# SPDX-License-Identifier: Apache-2.0
"""tools/build_kernel.sh com make, compiladores e servidores de mentira, e tools/kernel_report.py.

Confere a ordem, onde ele para, o que fica isolado e o que muda a identidade. Não compila nada.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import kernel_report  # noqa: E402
from test_compare_builds import elf  # noqa: E402

PROJECTS = ("kernel/mainline/sm8250", "device/samsung/r8q", "kernel/mainline/configs", "kernel/configs")
DTB = "arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb"
STUB = '''import os, sys
name = os.path.basename(sys.argv[0])[:-3]
args = sys.argv[1:]
if name == "patches" and args[0] == "groups":
    given = [b for a, b in zip(args, args[1:]) if a == "--group"] + ["bore"] * ("extreme-burst" in args)
    if "nenhum" in given:
        sys.exit("ERRO  grupo desconhecido: nenhum")
    print(" ".join(given))
    sys.exit()
if name == "patches" and args[0] == "id":
    import hashlib
    print(hashlib.sha256((" ".join(args[:-1]) + open(args[-1]).read()).encode()).hexdigest()[:12])
    sys.exit()
open(os.environ["LOG"], "a").write(" ".join([name, *args]) + "\\n")
if name == "kernel_config" and args[0] == "generate":
    open(args[args.index("--out") + 1] + "/.config", "w").write("CONFIG_ARM64=y\\n")
print(f"{name} rodou")
sys.exit(name + " " + (args or [""])[0] in os.environ.get("FAIL", "").split(",") or name in os.environ.get("FAIL", "").split(","))
'''
MAKE = '''#!/bin/bash
echo "make $*" >>"$LOG"
for a in "$@"; do case $a in O=*) out=${a#O=} ;; esac; done
[[ " $* " != *" rustavailable "* ]] || exit 0
[[ -z ${WARN:-} || " $* " != *strict* ]] || echo "a.c:1: warning: x [-Wincompatible-function-pointer-types-strict]"
[ -z "${BREAK:-}" ] || { echo "drivers/a.c:3:1: error: faltou ponto e vírgula"; exit 2; }
mkdir -p "$out/arch/arm64/boot/dts/qcom"
touch "$out/arch/arm64/boot/Image"
[[ " $* " != *" qcom/"* ]] || touch "$out/arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb"
'''


class BuildKernel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r8q-kernel-")
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.kit, self.ws, self.log, fakes = self.top / "kit", self.top / "ws", self.top / "log", self.top / "bin"
        for d in (self.kit / "tools", self.kit / "manifests/lock", self.kit / "tests/gpu_governor", self.kit / "tests/vm", self.kit / "research", fakes):
            d.mkdir(parents=True)
        shutil.copy(ROOT / "tools/build_kernel.sh", self.kit / "tools")
        shutil.copy(ROOT / "research/cmdline.txt", self.kit / "research")
        for name in ("tools/patches", "tools/kernel_config", "tools/gpu_opp", "tools/kernel_report", "tests/vm/run_vm", "tests/vm/run_cpu", "tests/vm/run_mem"):
            (self.kit / f"{name}.py").write_text(STUB)
        (self.kit / "tests/gpu_governor/run.sh").write_text('echo "gpu_governor $1" >>"$LOG"\n')
        for name in ("clang", "ld.lld", "llvm-nm", "rustc", "bindgen"):
            self.program(fakes / name, f'#!/bin/sh\necho "{name} ${{VERSION:-1}}"\n')
        self.program(fakes / "make", MAKE)
        self.env = {"PATH": f"{fakes}:{os.environ['PATH']}", "HOME": str(self.top), "LOG": str(self.log), "LC_ALL": "C.UTF-8", "GIT_CONFIG_GLOBAL": "/dev/null",
                    **{f"GIT_{who}_{what}": v for who in ("AUTHOR", "COMMITTER") for what, v in (("NAME", "t"), ("EMAIL", "t@example.com"))}}  # fmt: skip
        self.heads = {}
        for path in PROJECTS:
            repo = self.top / "servidor" / path
            repo.mkdir(parents=True)
            self.git(repo, "init", "-q")
            self.git(repo, "commit", "-q", "--allow-empty", "-m", path)
            self.heads[path] = self.git(repo, "rev-parse", "HEAD")
        self.lock()

    def program(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def git(self, repo, *args):
        return subprocess.run(["git", *args], cwd=repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def lock(self, **change):
        rows = "".join(f'<project path="{p}" name="{p}" revision="{change.get(p.split("/")[0], h)}"/>' for p, h in self.heads.items())
        (self.kit / "manifests/lock/recorte.xml").write_text(f'<manifest><remote name="r" fetch="file://{self.top}/servidor"/><default remote="r"/>{rows}</manifest>')

    def run_it(self, *stages, ws=None, **env):
        self.log.write_text("")
        r = subprocess.run([str(self.kit / "tools/build_kernel.sh"), str(ws or self.ws), *stages], env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return r.returncode, r.stdout, self.log.read_text().splitlines()

    def out(self, text):
        return Path(text.split("saída em ")[1].splitlines()[0])

    def test_caminho_padrao(self):
        code, out, log = self.run_it(R8Q_BUILD_JOBS="3")
        self.assertEqual(code, 0, out)
        self.assertEqual([" ".join(line.split()[:2]) for line in log if not line.startswith("make")],
                         ["patches apply", "patches status", "kernel_config generate", "kernel_config check", f"gpu_governor {self.ws}/{PROJECTS[0]}", "gpu_opp inventory", f"kernel_report {self.out(out)}"])  # fmt: skip
        self.assertIn("--switch --profile reference", log[0])
        for path, head in self.heads.items():
            self.assertEqual(self.git(self.ws / path, "rev-parse", "HEAD"), head)
        build = next(line for line in log if "Image modules" in line)
        for part in ("ARCH=arm64 LLVM=1 LLVM_IAS=1 -j3", "KBUILD_BUILD_USER=build-user", "Image modules qcom/sm8250-samsung-r8q.dtb"):
            self.assertIn(part, build)
        self.assertNotRegex(" ".join(log), "native|Ofast|force")
        self.assertEqual(self.out(out).parent, self.ws / "out-kernel")
        self.assertRegex(self.out(out).name, r"^reference-[0-9a-f]{12}$")
        # Não é um checkout do Android, e diz isso.
        self.assertFalse((self.ws / ".repo").exists())
        self.assertIn("Não é um checkout do Android", (self.ws / ".r8q-so-kernel").read_text())
        # Segunda vez: nada baixa de novo e a saída é a mesma.
        again = self.run_it("fetch", "config")
        self.assertIn(f"{PROJECTS[0]} já está em", again[1])
        self.assertEqual(self.out(again[1]), self.out(out))

    def test_identidade(self):
        """Grupo, compilador, revisão e fragmento extra mudam a pasta. Cada saída fica separada."""
        self.assertEqual(self.run_it("fetch")[0], 0)
        extra = self.top / "extra.config"
        extra.write_text("CONFIG_HZ_1000=y\n")
        seen = [self.out(self.run_it("config", **env)[1]) for env in ({}, {"R8Q_GROUPS": "bore"}, {"R8Q_PROFILE": "extreme-burst"}, {"VERSION": "2"}, {"R8Q_EXTRA_CONFIG": str(extra)})]
        self.assertEqual(len({p.name for p in seen}), 5, seen)
        self.assertEqual([p.name.rsplit("-", 1)[0] for p in seen], ["reference", "avulso", "extreme-burst", "reference", "reference"])
        self.assertTrue(all((p / "identidade.txt").read_text().startswith("perfil: ") for p in seen))
        self.lock(device="b" * 40)
        self.assertNotIn(self.out(self.run_it("config")[1]), seen)

    def test_grupos_chegam_na_politica(self):
        self.assertEqual(self.run_it("fetch")[0], 0)
        log = self.run_it("patch", "config", R8Q_PROFILE="extreme-burst")[2]
        self.assertIn("--switch --profile reference --group bore", log[0])
        self.assertRegex(" ".join(log), r"kernel_config check --config \S+ --group bore")
        code, out, log = self.run_it("patch", R8Q_GROUPS="nenhum")
        self.assertEqual((code, log), (1, []))
        self.assertIn("grupo desconhecido: nenhum", out)

    def test_vm_debug_e_cfi_em_outra_pasta(self):
        self.assertEqual(self.run_it("fetch", "config")[0], 0)
        code, out, log = self.run_it("vm", "debug", "cfi")  # sem build antes: a VM não depende dele
        self.assertEqual(code, 0, out)
        main = self.out(out)
        text = "\n".join(log)
        self.assertIn(f"kernel_config generate --workspace {self.ws} --out {main}-vm", text)
        self.assertIn(f"--extra {self.kit}/tests/vm/vm.config --extra {self.kit}/tests/vm/debug.config", text)
        self.assertIn(f"run_vm --kernel-out {main}-vm --cmdline androidboot.", text)
        self.assertIn(f"run_cpu --kernel-out {main}-vm", text)
        self.assertIn(f"run_mem --kernel-out {main}-vm", text)
        self.assertIn(f"run_mem --kernel-out {main}-debug --part integridade", text)
        self.assertIn(f"run_vm --kernel-out {main}-debug", text)
        self.assertNotIn(f"run_cpu --kernel-out {main}-debug", text)
        self.assertRegex(text, rf"O={main}-cfi .*KCFLAGS=-Wincompatible-function-pointer-types-strict")
        self.assertTrue((Path(f"{main}-vm") / DTB).exists())
        code, out, _ = self.run_it("cfi", WARN="1")
        self.assertEqual(code, 1)
        self.assertIn("o CFI derruba o kernel ali", out)

    def test_para_na_primeira_falha(self):
        code, out, log = self.run_it(FAIL="patches apply")
        self.assertEqual((code, [line.split()[1] for line in log]), (1, ["apply"]))
        self.assertIn("a etapa patch falhou", out)
        code, out, log = self.run_it(FAIL="kernel_config check")
        self.assertEqual(code, 1)
        self.assertNotIn("Image modules", "\n".join(log))
        code, out, log = self.run_it("config", "build", "report", BREAK="1")
        self.assertEqual(code, 1)
        self.assertIn("drivers/a.c:3:1: error: faltou ponto e vírgula", out)
        self.assertNotIn("kernel_report", "\n".join(log))

    def test_nao_mexe_no_que_nao_e_dele(self):
        self.ws.mkdir()
        (self.ws / "trabalho.txt").write_text("x")
        code, out, _ = self.run_it("fetch")
        self.assertEqual(code, 1)
        self.assertIn("tem outros arquivos", out)
        self.assertEqual([p.name for p in self.ws.iterdir()], ["trabalho.txt"])
        other = self.top / "outro"
        self.assertEqual(self.run_it("fetch", ws=other)[0], 0)
        self.git(other / PROJECTS[1], "commit", "-q", "--allow-empty", "-m", "patch local")
        self.assertEqual(self.run_it("fetch", ws=other)[0], 0)  # patch por cima da base continua lá
        self.git(self.top / "servidor" / PROJECTS[1], "commit", "-q", "--allow-empty", "-m", "novo")
        self.heads[PROJECTS[1]] = self.git(self.top / "servidor" / PROJECTS[1], "rev-parse", "HEAD")
        self.lock()
        code, out, _ = self.run_it("fetch", ws=other)
        self.assertEqual(code, 1)
        self.assertIn("Use um workspace novo", out)

    def rom(self, version):
        """Servidores com o que a etapa prebuilts lê. O crDroid pede `version`, e o Soong diz outra."""
        tool = "print(open('vendor/lineage/release/flag_values/v').read().strip())"
        files = {"vendor/lineage": {"tools/get_clang_version.py": tool, "release/flag_values/v": version, "vars/x": "", "build/tools/select_kernel_libclang.sh": 'echo "$3/clang-r1/lib"\n'},
                 "build/soong": {"cc/config/global.go": '\tClangDefaultVersion = "clang-r1"\n', "rust/config/global.go": '\tRustDefaultVersion = "1.0"\n', "rust/bindgen.go": '\tbindgenClangVersion = "clang-r1"\n'},
                 "prebuilts/clang/host/linux-x86": {f"clang-{v}/bin/{n}": f"#!/bin/sh\necho {n} {v} $LIBCLANG_PATH\n" for v in ("r1", "r2", "stable") for n in ("clang", "ld.lld", "llvm-nm")},
                 "prebuilts/rust-toolchain/linux-x86": {"1.0/bin/rustc": "#!/bin/sh\necho rustc da ROM\n"},
                 "prebuilts/clang-tools": {"linux-x86/bin/bindgen": "#!/bin/sh\necho bindgen da ROM\n"}}  # fmt: skip
        for path, content in files.items():
            repo = self.top / "servidor" / path
            for name, text in content.items():
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                self.program(repo / name, text)
            self.git(repo, "init", "-q")
            for option in ("allowFilter", "allowAnySHA1InWant"):
                self.git(repo, "config", f"uploadpack.{option}", "true")
            self.git(repo, "add", "-A")
            self.git(repo, "commit", "-q", "--allow-empty", "-m", path)
            self.heads[path] = self.git(repo, "rev-parse", "HEAD")
        self.lock()

    def test_prebuilts_segue_o_clang_do_crdroid(self):
        self.rom("clang-r2")
        code, out, _ = self.run_it("fetch", "prebuilts", "config")
        self.assertEqual(code, 0, out)
        self.assertIn("a ROM usa clang-r2 e Rust 1.0", out)
        clangs = self.ws / "prebuilts/clang/host/linux-x86"
        self.assertEqual(sorted(p.name for p in clangs.glob("clang-*")), ["clang-r1", "clang-r2"])
        self.assertIn(f"clang r2 {clangs}/clang-r1/lib", (self.out(out) / "identidade.txt").read_text())
        # Um workspace antigo, só com a pasta errada, recebe a que falta.
        self.git(clangs, "sparse-checkout", "set", "--cone", "clang-r1")
        self.assertFalse((clangs / "clang-r2").exists())
        self.assertEqual(self.run_it("prebuilts")[0], 0)
        self.assertTrue((clangs / "clang-r2/bin/clang").exists())

    def test_prebuilts_sem_troca_usa_o_do_soong(self):
        self.rom("")
        code, out, _ = self.run_it("fetch", "prebuilts")
        self.assertEqual(code, 0, out)
        self.assertIn("a ROM usa clang-r1 e Rust 1.0", out)

    def test_checkout_completo_nao_baixa_nada(self):
        self.assertEqual(self.run_it("fetch")[0], 0)
        (self.ws / ".repo").mkdir()
        self.lock(kernel="c" * 40)
        code, out, _ = self.run_it("fetch", "prebuilts")
        self.assertEqual(code, 0, out)
        self.assertIn("é um checkout completo", out)

    def test_commit_que_sumiu(self):
        self.lock(kernel="d" * 40)
        code, out, _ = self.run_it("fetch")
        self.assertEqual(code, 1)
        self.assertIn("tools/doctor.sh", out)

    def test_argumentos(self):
        for args, text in ((("flash",), "etapa desconhecida: flash"), (("--force",), "etapa desconhecida")):
            code, out, log = self.run_it(*args)
            self.assertEqual((code, log), (1, []))
            self.assertIn(text, out)
        self.assertIn("tem espaço", self.run_it(ws=self.top / "com espaço")[1])
        self.assertIn("R8Q_BUILD_JOBS é um número", self.run_it(R8Q_BUILD_JOBS="4 x")[1])
        self.assertEqual(self.run_it("fetch")[0], 0)
        self.assertIn("não há bin/clang em R8Q_LLVM", self.run_it("config", R8Q_LLVM=str(self.ws))[1])


class Report(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)

    def build(self, name, memory=0x1B10000, config="", symbols="0x1\ta\tvmlinux\tEXPORT\n0x2\tb\tvmlinux\tEXPORT\n", modules=("a.ko",), text=100, log=""):
        out = self.top / name
        (out / DTB).parent.mkdir(parents=True)
        (out / "include/config").mkdir(parents=True)
        (out / DTB).write_bytes(b"dtb")
        (out / "arch/arm64/boot/Image").write_bytes(bytes(16) + struct.pack("<Q", memory) + bytes(32) + b"ARMd" + bytes(40))
        (out / ".config").write_text('CONFIG_CC_VERSION_TEXT="clang 22"\nCONFIG_RUST=y\n' + config)
        (out / "Module.symvers").write_text(symbols)
        (out / "include/config/kernel.release").write_text("7.4.0-teste\n")
        (out / "vmlinux").write_bytes(elf({".text": bytes(text), ".rodata": bytes(8)}))
        (out / "build.log").write_text(log)
        for m in modules:
            (out / m).write_bytes(b"")
        return out

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/kernel_report.py"), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return r.returncode, r.stdout

    def test_folga_de_boot(self):
        """O kernel começa em 0x8000 e o DTB em 0x1f00000: é a conta do bootloader."""
        good = self.build("bom")
        self.assertEqual(kernel_report.collect(good)["boot_room"], 0x1F00000 - 0x8000 - 0x1B10000)
        self.assertEqual(self.run_tool(good)[0], 0)
        code, out = self.run_tool(self.build("grande", memory=0x1F00000))
        self.assertEqual(code, 1)
        self.assertIn("passa por cima do DTB", out)

    def test_diferenca(self):
        base = self.build("base")
        new = self.build("novo", config="CONFIG_SCHED_BORE=y\n", symbols="0x9\ta\tvmlinux\tEXPORT\n0x2\tb\tvmlinux\tEXPORT\n0x3\tc\tvmlinux\tEXPORT\n",
                         modules=("b.ko",), text=150, memory=0x1B20000, log="x.c:1: warning: y\n")  # fmt: skip
        code, out = self.run_tool(new, "--base", base, "--json", self.top / "r.json")
        self.assertEqual(code, 0, out)
        for text in ("CONFIG_SCHED_BORE: n → y", "1 com o mesmo CRC, 1 com outro, 0 saíram, 1 entraram", "saiu: a.ko", "entrou: b.ko", "seção .text: 100 → 150 (+50, +50.00%)",
                     "avisos do compilador: 1", "folga", "DTB: igual"):  # fmt: skip
            self.assertIn(text, out)
        data = json.loads((self.top / "r.json").read_text())
        self.assertEqual(data["delta"]["symbols"]["crc_changed"], ["a"])
        self.assertNotIn("symvers", data)

    def test_binder_que_some_aparece(self):
        base = self.build("base", config="CONFIG_ANDROID_BINDER_IPC_RUST=y\n")
        new = self.build("lto", config="CONFIG_LTO_CLANG_THIN=y\n# CONFIG_ANDROID_BINDER_IPC_RUST is not set\n")
        self.assertIn("CONFIG_ANDROID_BINDER_IPC_RUST: y → n", self.run_tool(new, "--base", base)[1])

    def test_pasta_errada(self):
        self.assertEqual(self.run_tool(self.top)[0], 2)


if __name__ == "__main__":
    unittest.main()
