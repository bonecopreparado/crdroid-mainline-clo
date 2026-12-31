#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Inicia um kernel do r8q no QEMU e confere o que o Android usa até o boot.

Precisa de um diretório de saída do Kbuild (O=) já compilado com o .config do
aparelho mais vm.config. O resultado vale para o código e para a configuração,
não para o hardware: DTB, drivers Qualcomm e bootloader Samsung ficam de fora.

São três boots em paralelo:
  funcional   interfaces do Android e recusa de módulos incompatíveis
  protecoes   falhas provocadas pelo LKDTM, com o pseudo-NMI desligado
  queda       um BUG com a cmdline original tem que virar panic e reinício

Exemplo:
  run_vm.py --kernel-out out-vm --cmdline "$(cat cmdline)"
"""

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
MODULES = {
    "valido": "CARREGADO",
    "vermagic": "RECUSADO",
    "crc": "RECUSADO",
    "sem-crc": "RECUSADO",
}


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    if r.returncode:
        sys.exit(f"falhou: {' '.join(map(str, cmd))}\n{r.stdout[-3000:]}")
    return r.stdout


def cpio(entries):
    """Arquivo newc com dono root e horário zero, para sair sempre igual."""
    out = bytearray()
    for ino, (name, mode, data) in enumerate(entries + [("TRAILER!!!", 0, b"")], 1):
        head = "070701" + "".join(
            f"{v:08x}" for v in (ino, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0)
        )
        out += head.encode() + name.encode() + b"\0"
        out += b"\0" * (-len(out) % 4) + data
        out += b"\0" * (-len(out) % 4)
    return bytes(out)


def build_module(tmp, args, name):
    src = tmp / name
    shutil.copytree(HERE / name, src)
    run(["make", "-C", args.kernel_out.resolve(), f"M={src}", "ARCH=arm64", "LLVM=1", "LLVM_IAS=1", "modules"])
    return src


def build_initramfs(tmp, args):
    init = tmp / "init"
    run([args.cc, "-O1", "-static", "-Wall", "-o", init, HERE / "init.c"])
    entries = [("mod", 0o40755, b""), ("dev", 0o40755, b""), ("init", 0o100755, init.read_bytes())]
    if args.policy != "none":
        policy = tmp / "policy.bin"
        run(["secilc", "-o", policy, "-f", os.devnull, HERE / "policy.cil"])
        entries.append(("policy", 0o100644, policy.read_bytes()))
    if args.modules:
        ko = build_module(tmp, args, "probe") / "probe.ko"
        entries.append(("mod/valido.ko", 0o100644, ko.read_bytes()))
        for variant in ("vermagic", "crc", "sem-crc"):
            out = tmp / f"{variant}.ko"
            run([sys.executable, HERE / "corrupt_module.py", ko, variant, out])
            entries.append((f"mod/{variant}.ko", 0o100644, out.read_bytes()))
        driver = args.kernel_out / "drivers/power/supply/max77705_charger.ko"
        if driver.exists():
            fake = build_module(tmp, args, "charger") / "fake_charger.ko"
            entries.append(("chg", 0o40755, b""))
            entries += [(f"chg/{ko.name}", 0o100644, ko.read_bytes()) for ko in (driver, fake)]
    path = tmp / "initramfs.cpio"
    path.write_bytes(cpio(entries))
    return path


def boot(args, initramfs, mode):
    cmdline = args.cmdline
    if mode == "protecoes":
        cmdline = re.sub(r"\birqchip\.gicv3_pseudo_nmi=\S+", "", cmdline)
    if mode == "queda":
        cmdline = re.sub(r"\bpanic=\d+", "", cmdline) + " panic=1"
    extra = "" if mode == "funcional" else f" r8qvm.modo={mode}"
    cmdline = f"{cmdline} console=ttyAMA0 loglevel=7 rdinit=/init{extra}".strip()
    cmd = [
        "qemu-system-aarch64", "-M", "virt,gic-version=3", "-cpu", args.cpu, "-smp", "4", "-m", "2048",
        "-nographic", "-nic", "none", "-no-reboot", "-device", "qemu-xhci,id=x", "-device", "usb-tablet,bus=x.0",
        "-kernel", args.kernel_out / "arch/arm64/boot/Image", "-initrd", initramfs, "-append", cmdline,
    ]  # fmt: skip
    try:
        r = subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=args.timeout)  # fmt: skip
        return r.stdout.decode(errors="replace"), False
    except subprocess.TimeoutExpired as e:
        return (e.stdout or b"").decode(errors="replace"), True


def reported(log, expect_modules):
    """Resultados que o init.c escreveu. O log do kernel pode cair no meio da linha."""
    results = []
    for m in re.finditer(r"TEST (\S+) (PASS|FAIL|SKIP|CARREGADO|RECUSADO)[ ]?([^\r\n\[]*)", log):
        name, state, detail = m.groups()
        if name.startswith("modulo-"):
            want = expect_modules.get(name[7:])
            detail = f"{state} ({detail.strip()}), esperado {want}"
            state = "PASS" if m.group(2) == want else "FAIL"
        results.append({"name": name, "state": state, "detail": detail.strip()})
    return results


def judge(mode, log, timed_out, expect_modules):
    results = reported(log, expect_modules)
    if mode == "queda":
        if any(r["name"] == "queda" for r in results):
            return [r for r in results if r["name"] == "queda"]
        ok = not timed_out and "Kernel panic - not syncing" in log and re.search(r"Rebooting in \d+ seconds", log)
        detail = "panic e reinício" if ok else "congelou" if timed_out else "parou sem panic"
        return [{"name": "queda", "state": "PASS" if ok else "FAIL", "detail": f"BUG com a cmdline do aparelho: {detail}"}]
    results = [dict(r, name=f"fim-{mode}") if r["name"] == "fim" else r for r in results]
    if not any(r["name"] == f"fim-{mode}" for r in results):
        results.append({"name": f"fim-{mode}", "state": "FAIL", "detail": "a VM parou antes do fim" + (" (timeout)" if timed_out else "")})
    if mode == "protecoes":
        back = re.search(r"lkdtm: (ok: control flow unchanged|FAIL: stack return address was redirected)", log)
        state = "SKIP" if not back else "PASS" if back.group(1).startswith("ok") else "FAIL"
        results.append({"name": "protecao-shadow-stack", "state": state, "detail": back.group(1) if back else "sem resposta do LKDTM"})
        return results
    m = re.search(r"Unknown kernel command line parameters \"([^\"]*)\"", log)
    unknown = [p for p in (m.group(1).split() if m else []) if not p.startswith("androidboot.")]
    results.append({
        "name": "cmdline-parametros", "state": "FAIL" if unknown else "PASS",
        "detail": "sem consumidor no kernel: " + (" ".join(unknown) or "nenhum"),
    })  # fmt: skip
    bad = re.findall(r"^.*(?:CFI failure|BUG:|Oops|Kernel panic|WARNING: CPU|WARNING: .* at ).*$", log, re.M)
    results.append({"name": "sem-oops", "state": "FAIL" if bad else "PASS", "detail": "; ".join(b.strip() for b in bad[:5]) or "nenhum"})
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--kernel-out", type=pathlib.Path, required=True, help="saída do Kbuild com Image e Module.symvers")
    ap.add_argument("--cmdline", default="", help="cmdline do aparelho, para conferir se o kernel conhece os parâmetros")
    ap.add_argument("--cpu", default="cortex-a76")
    ap.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    ap.add_argument("--policy", choices=["minimal", "none"], default="minimal")
    ap.add_argument("--no-modules", dest="modules", action="store_false")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--log", type=pathlib.Path, help="guarda o console dos três boots")
    ap.add_argument("--json", type=pathlib.Path, help="guarda os resultados")
    args = ap.parse_args()
    modes = ["funcional", "protecoes", "queda"]
    with tempfile.TemporaryDirectory(prefix="r8q-vm-") as d:
        initramfs = build_initramfs(pathlib.Path(d), args)
        with concurrent.futures.ThreadPoolExecutor(len(modes)) as pool:
            outcome = list(pool.map(lambda mode: boot(args, initramfs, mode), modes))
    if args.log:
        args.log.write_text("".join(f"===== boot {mode} =====\n{log}\n" for mode, (log, _) in zip(modes, outcome)))
    results = [r for mode, (log, timed_out) in zip(modes, outcome) for r in judge(mode, log, timed_out, MODULES)]
    for r in results:
        print(f"{r['state']:5} {r['name']}: {r['detail']}")
    failed = [r["name"] for r in results if r["state"] == "FAIL"]
    print(f"\n{len(results)} verificações, {len(failed)} falhas")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
