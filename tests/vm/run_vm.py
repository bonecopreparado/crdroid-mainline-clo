#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Inicia um kernel do r8q no QEMU e confere o que o Android usa até o boot.

Precisa de um diretório de saída do Kbuild (O=) já compilado com o .config do
aparelho mais vm.config. O resultado vale para o código e para a configuração,
não para o hardware: DTB, drivers Qualcomm e bootloader Samsung ficam de fora.

São três cenários em paralelo:
  funcional   interfaces do Android e recusa de módulos incompatíveis
  protecoes   falhas provocadas pelo LKDTM, com o pseudo-NMI desligado
  queda       a cmdline do aparelho e as sementes zeradas que o bootloader dele entrega;
              um BUG tem que virar panic e reinício, e o log tem que estar lá no boot seguinte,
              tanto para o port quanto para um recovery com o kernel da Samsung.
              Depois, um pedido de recovery tem que chegar ao registrador que o bootloader lê

Com o fragmento debug.config, os mesmos testes rodam sob KASAN, lockdep e kmemleak e
ganham a falta de memória provocada. Serve para achar defeito, não para medir.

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
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import fdt  # noqa: E402

MACHINE = "virt,gic-version=3"
MODULES = {
    "valido": "CARREGADO",
    "vermagic": "RECUSADO",
    "crc": "RECUSADO",
    "sem-crc": "RECUSADO",
}
RAM_BASE, RAMOOPS = 0x40000000, "/reserved-memory/ramoops@9fa00000"
# O mapa do kernel 4.19 da Samsung (kona-sec-memory-common.dtsi): um registro de panic e o console,
# com 256 KiB cada. O cabeçalho é o mesmo no 7.4: assinatura, início e tamanho.
STOCK_DUMP, STOCK_CONSOLE, STOCK_SIZE, RAM_SIG = 0, 0x40000, 0x40000, 0x43474244
# O registrador do PMIC em que o kernel da Samsung deixa o pedido para o bootloader e os valores
# dela (qpnp_pon_set_restart_reason e sec_debug.h), já deslocados para os bits 7:1.
PMIC, PMIC_RAM, PON_REASON = "/soc@0/spmi@c440000/pmic@0", 0x9FB00000, 0x88F
STOCK_RECOVERY, STOCK_NORMAL = 0x01 << 1, 0x14 << 1
# Com a memória negada no meio do registro de uma IRQ, /proc/irq/N nasce incompleto e o v7.4 avisa
# ao apagar o arquivo que faltou. É do código de upstream e só acontece com a falha provocada.
FAULT_NOISE = re.compile(r"WARNING: fs/proc/generic\.c:\d+ at remove_proc_entry\b")


SAVED = ("console-no-recovery-da-samsung", "log-no-recovery-da-samsung", "log-da-queda", "console-da-queda")
RESTART = ("pedido-de-recovery-usado-uma-vez", "pedido-de-recovery-chega-ao-bootloader")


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
        pmic = build_module(tmp, args, "pmic") / "fake_pmic.ko"
        entries += [("pmic", 0o40755, b""), ("pmic/fake_pmic.ko", 0o100644, pmic.read_bytes())]
    path = tmp / "initramfs.cpio"
    path.write_bytes(cpio(entries))
    return path


def qemu(args, machine=MACHINE):
    return [
        "qemu-system-aarch64", "-M", machine, "-cpu", args.cpu, "-smp", "4", "-m", "2048",
        "-nographic", "-nic", "none", "-no-reboot", "-device", "qemu-xhci,id=x", "-device", "usb-tablet,bus=x.0",
    ]  # fmt: skip


def put_node(dtb, path, props):
    """Cria o nó com estas propriedades, em bytes. O phandle do outro DTB não vale neste."""
    run(["fdtput", "-p", "-c", dtb, path])
    for name, raw in props.items():
        if name != "phandle":
            run(["fdtput", "-t", "bx", dtb, path, name, *(f"{b:x}" for b in raw)])


def add_phone(args, dtb):
    """Copia o ramoops e o PMIC do DTB do aparelho para o da VM e devolve o endereço do ramoops."""
    source = args.kernel_out / "arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb"
    phone = fdt.parse(source.read_bytes()) if source.exists() else None
    ramoops, pmic = (phone and phone.find(path) for path in (RAMOOPS, PMIC))
    if ramoops is None or pmic is None:
        return None
    cells, area = {"#address-cells": bytes([0, 0, 0, 2])}, struct.pack(">4I", 0, PMIC_RAM, 0, 0x10000)
    put_node(dtb, "/reserved-memory", {**cells, "#size-cells": bytes([0, 0, 0, 2]), "ranges": b""})
    put_node(dtb, RAMOOPS, ramoops.props)
    put_node(dtb, f"/reserved-memory/pmic@{PMIC_RAM:x}", {"reg": area, "no-map": b""})
    put_node(dtb, "/spmi", {**cells, "#size-cells": bytes(4), "compatible": b"r8qvm,fake-spmi\0", "reg": area})
    put_node(dtb, "/spmi/pmic@0", pmic.props)
    put_node(dtb, "/spmi/pmic@0/pon@800", pmic.child("pon@800").props)
    return ramoops.u32("reg")[1]


def stock_zone(raw, at):
    """O texto que o kernel da Samsung acharia neste ponto da memória, vazio se nenhum."""
    sig, start, size = struct.unpack_from("<3I", raw, at)
    data = raw[at + 12 : at + STOCK_SIZE]
    if sig != RAM_SIG or size > len(data) or start > size:
        return b""
    text = data[start:size] + data[:start]
    head = re.match(rb"====\d+\.\d+-C\n", text)
    if not head:
        return text
    try:
        # O deflate.c dela usa uma janela de 2 KiB. Serve porque a saída inteira fica na memória.
        return zlib.decompressobj(-11).decompress(text[head.end() :])
    except zlib.error:
        return b""


def zero_seeds(args, tmp, image, initramfs, cmdline):
    """Opções do QEMU para um boot com as sementes zeradas, como o bootloader da Samsung as deixa.

    Com -kernel, o QEMU troca rng-seed por bytes aleatórios a cada partida, até no DTB dado por
    -dtb. Por isso cada peça vai direto para a memória e um trecho mínimo passa o DTB ao kernel.
    """
    stub_at, kernel_at, dtb_at, initrd_at = 0x40100000, 0x40200000, 0x48000000, 0x49000000
    dtb, stub = tmp / "sementes.dtb", tmp / "entrada.bin"
    run(qemu(args, f"{MACHINE},dumpdtb={dtb}"))
    chosen = {"rng-seed": ("bx", ["0"] * 32), "kaslr-seed": ("x", ["0", "0"]), "bootargs": ("s", [cmdline]),
              "linux,initrd-start": ("x", ["0", f"{initrd_at:x}"]),
              "linux,initrd-end": ("x", ["0", f"{initrd_at + initramfs.stat().st_size:x}"])}  # fmt: skip
    for name, (kind, values) in chosen.items():
        run(["fdtput", "-t", kind, dtb, "/chosen", name, *values])
    ramoops = add_phone(args, dtb)
    # ldr x0, dtb; mov x1, xzr; mov x2, xzr; mov x3, xzr; ldr x4, kernel; br x4
    code = (0x580000C0, 0xAA1F03E1, 0xAA1F03E2, 0xAA1F03E3, 0x58000084, 0xD61F0080)
    stub.write_bytes(struct.pack("<6I2Q", *code, dtb_at, kernel_at))
    files = ((stub, stub_at), (image, kernel_at), (dtb, dtb_at), (initramfs, initrd_at))
    out = [x for path, at in files for x in ("-device", f"loader,file={path},addr={at:#x},force-raw=on")]
    return [*out, "-device", f"loader,addr={stub_at:#x},cpu-num=0"], ramoops


def start(cmd, timeout):
    try:
        r = subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return r.stdout.decode(errors="replace"), False
    except subprocess.TimeoutExpired as e:
        return (e.stdout or b"").decode(errors="replace"), True


def crash(args, tmp, image, initramfs, cmdline):
    """Derruba o kernel, lê a memória como a Samsung leria e inicia de novo com a mesma memória."""
    ram = tmp / "ram"
    loaders, ramoops = zero_seeds(args, tmp, image, initramfs, cmdline)
    cmd = [*qemu(args, f"{MACHINE},memory-backend=ram"), "-object", f"memory-backend-file,id=ram,size=2048M,mem-path={ram},share=on", *loaders]
    ram.touch()
    os.truncate(ram, 2048 << 20)

    def reason(value=None):
        """Lê o pedido que está no PMIC, ou deixa um como se fosse do boot anterior."""
        with ram.open("r+b", buffering=0) as f:
            f.seek(PMIC_RAM - RAM_BASE + PON_REASON)
            return f.read(1)[0] if value is None else f.write(bytes([value]))

    reason(STOCK_RECOVERY)
    log, timed_out = start(cmd, args.timeout)
    if ramoops is None:
        return log + "".join(f"\nTEST {name} SKIP sem o DTB do r8q em --kernel-out" for name in SAVED + RESTART), timed_out
    with ram.open("rb") as f:
        f.seek(ramoops - RAM_BASE)
        raw = f.read(1 << 20)
    for name, at, text in ((SAVED[0], STOCK_CONSOLE, b"Kernel panic - not syncing"), (SAVED[1], STOCK_DUMP, b"kernel BUG at")):
        found = stock_zone(raw, at)
        detail = "tem o panic" if text in found else "não tem o panic" if found else "nada onde a Samsung procura"
        log += f"\nTEST {name} {'PASS' if text in found else 'FAIL'} {detail}\n"
    if timed_out:
        return log, timed_out
    left = reason()
    reason(STOCK_NORMAL)
    log += start(cmd, args.timeout)[0]
    for name, value, want in ((RESTART[0], left, 0), (RESTART[1], reason(), STOCK_RECOVERY)):
        state = "SKIP" if not args.modules else "PASS" if value == want else "FAIL"
        log += f"\nTEST {name} {state} registrador {value:#04x}, esperado {want:#04x}\n"
    return log, timed_out


def boot(args, tmp, initramfs, mode):
    cmdline = args.cmdline
    if mode == "protecoes":
        cmdline = re.sub(r"\birqchip\.gicv3_pseudo_nmi=\S+", "", cmdline)
    if mode == "queda":
        cmdline = re.sub(r"\bpanic=\d+", "", cmdline) + " panic=1"
    extra = "" if mode == "funcional" else f" r8qvm.modo={mode}"
    if args.debug:
        extra += " kasan_multi_shot"
    cmdline = f"{cmdline} console=ttyAMA0 loglevel=7 rdinit=/init{extra}".strip()
    image = args.kernel_out.resolve() / "arch/arm64/boot/Image"
    if mode == "queda":
        return crash(args, tmp, image, initramfs, cmdline)
    return start([*qemu(args), "-kernel", image, "-initrd", initramfs, "-append", cmdline], args.timeout)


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


def judge(mode, log, timed_out, expect_modules, debug=False):
    results = reported(log, expect_modules)
    kaslr = re.search(r"KASLR (enabled|disabled[^\r\n]*)", log)
    kaslr = kaslr.group(1) if kaslr else "sem resposta"
    if mode == "queda":
        saved = {r["name"]: r for r in results}
        results = [r for r in results if r["name"] == "queda"]
        if not results:
            ok = not timed_out and "Kernel panic - not syncing" in log and re.search(r"Rebooting in \d+ seconds", log)
            detail = "panic e reinício" if ok else "congelou" if timed_out else "parou sem panic"
            results.append({"name": "queda", "state": "PASS" if ok else "FAIL", "detail": f"BUG com a cmdline do aparelho: {detail}"})
        ok = "ignoring all-zero rng-seed" in log
        results.append({"name": "semente-zerada", "state": "PASS" if ok else "FAIL", "detail": "não vale como entropia" if ok else "contada como entropia"})
        # Não é defeito do kernel: sem semente não há KASLR, e o log tem que dizer isso.
        ok = kaslr == "disabled due to lack of seed"
        results.append({"name": "kaslr-sem-semente", "state": "PASS" if ok else "FAIL", "detail": f"KASLR {kaslr}"})
        results += [saved.get(name) or {"name": name, "state": "FAIL", "detail": "sem resposta depois do reinício"} for name in SAVED + RESTART]
        return results
    results = [dict(r, name=f"fim-{mode}") if r["name"] == "fim" else r for r in results]
    if not any(r["name"] == f"fim-{mode}" for r in results):
        results.append({"name": f"fim-{mode}", "state": "FAIL", "detail": "a VM parou antes do fim" + (" (timeout)" if timed_out else "")})
    if mode == "protecoes":
        back = re.search(r"lkdtm: (ok: control flow unchanged|FAIL: stack return address was redirected)", log)
        state = "SKIP" if not back else "PASS" if back.group(1).startswith("ok") else "FAIL"
        results.append({"name": "protecao-shadow-stack", "state": state, "detail": back.group(1) if back else "sem resposta do LKDTM"})
        return results
    results.append({"name": "kaslr-com-semente", "state": "PASS" if kaslr == "enabled" else "FAIL", "detail": f"KASLR {kaslr}"})
    m = re.search(r"Unknown kernel command line parameters \"([^\"]*)\"", log)
    unknown = [p for p in (m.group(1).split() if m else []) if not p.startswith("androidboot.")]
    results.append({
        "name": "cmdline-parametros", "state": "FAIL" if unknown else "PASS",
        "detail": "sem consumidor no kernel: " + (" ".join(unknown) or "nenhum"),
    })  # fmt: skip
    bad = re.findall(r"^.*(?:CFI failure|BUG:|Oops|Kernel panic|WARNING: (?!Unprivileged eBPF)).*$", log, re.M)
    known = [b for b in bad if debug and FAULT_NOISE.search(b)]
    bad = [b for b in bad if b not in known]
    detail = "; ".join(b.strip() for b in bad[:5]) or "nenhum"
    if known:
        detail += f" (fora {len(known)} avisos de /proc/irq do v7.4 com a memória negada)"
    results.append({"name": "sem-oops", "state": "FAIL" if bad else "PASS", "detail": detail})
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--kernel-out", type=pathlib.Path, required=True, help="saída do Kbuild com Image e Module.symvers")
    ap.add_argument("--cmdline", default="", help="cmdline do aparelho, para conferir se o kernel conhece os parâmetros")
    ap.add_argument("--cpu", default="cortex-a76")
    ap.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    ap.add_argument("--policy", choices=["minimal", "none"], default="minimal")
    ap.add_argument("--no-modules", dest="modules", action="store_false")
    ap.add_argument("--timeout", type=int, help="segundos por boot; o padrão é 120, ou 900 no kernel de depuração")
    ap.add_argument("--log", type=pathlib.Path, help="guarda o console dos três cenários")
    ap.add_argument("--json", type=pathlib.Path, help="guarda os resultados")
    args = ap.parse_args()
    args.debug = "CONFIG_KASAN=y\n" in (args.kernel_out / ".config").read_text()
    args.timeout = args.timeout or (900 if args.debug else 120)
    modes = ["funcional", "protecoes", "queda"]
    with tempfile.TemporaryDirectory(prefix="r8q-vm-") as d:
        tmp = pathlib.Path(d)
        initramfs = build_initramfs(tmp, args)
        with concurrent.futures.ThreadPoolExecutor(len(modes)) as pool:
            outcome = list(pool.map(lambda mode: boot(args, tmp, initramfs, mode), modes))
    if args.log:
        args.log.write_text("".join(f"===== boot {mode} =====\n{log}\n" for mode, (log, _) in zip(modes, outcome)))
    results = [r for mode, (log, timed_out) in zip(modes, outcome) for r in judge(mode, log, timed_out, MODULES, args.debug)]
    for r in results:
        print(f"{r['state']:5} {r['name']}: {r['detail']}")
    failed = [r["name"] for r in results if r["state"] == "FAIL"]
    print(f"\n{len(results)} verificações, {len(failed)} falhas")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
