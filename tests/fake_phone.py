# SPDX-License-Identifier: Apache-2.0
"""Um r8q de mentira para o coletor de sessões: sysfs, procfs, dumpsys e am. Nenhum aparelho participa.

Os números são inventados e só provam as ferramentas. As respostas seguem SurfaceFlinger::dumpStats,
ThermalManagerService e o icc_summary_show() do kernel.
"""
import os
import stat
import struct
from pathlib import Path

FREQ = {0: (300000, 1804800), 4: (710400, 2419200), 7: (844800, 2841600)}
LAYER = "SurfaceView[com.exemplo.jogo/com.exemplo.jogo.Main](BLAST)#412"
DUMPSYS = r'''#!/usr/bin/env python3
import json, os, sys, time
state = json.load(open(os.environ["FAKE_STATE"]))
args, now = sys.argv[1:], time.clock_gettime_ns(time.CLOCK_MONOTONIC)
if args == ["thermalservice"]:
    print("IsStatusOverride: false\nThermalEventListeners:\nThermal Status: %d\nCached temperatures:" % state["status"])
elif args == ["SurfaceFlinger", "--list"]:
    print("\n".join(["Wallpaper BBQ wrapper#51", "com.exemplo.jogo/com.exemplo.jogo.Main#399", *state["layers"], "StatusBar#77"]))
elif args[:2] == ["SurfaceFlinger", "--latency"]:
    print(8333333)
    period, first = state["period"], state["start"]
    last = (now - first) // period
    if args[2] == state["layers"][-1]:
        for n in range(max(0, last - 126), last + 1):
            shown = first + n * period + (period * 2 if n % 20 == 19 else 0)  # um engasgo a cada vinte
            print("%d\t%d\t%d" % (first + n * period, shown, shown - 1000))
        print("%d\t%d\t%d" % (now, 2**63 - 1, now))
    print()
else:
    sys.exit("dumpsys inesperado: %r" % args)
'''


def put(root, path, text):
    file = root / path.lstrip("/")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"{text}\n")


def gpu_stream(parts):
    """Fluxo de contadores como o msm_perfcntr.c grava: hora em 19,2 MHz, ordem, zero e ciclos.

    parts: [(MHz, amostras de 50 ms)]. Entre uma parte e outra a GPU desliga e o seq volta a zero."""
    out, stamp, cycles = b"", 10**9, 10**12
    for mhz, count in parts:
        for seq in range(count):
            out += struct.pack("<QIIQ", stamp, seq, 0, cycles)
            stamp, cycles = stamp + 960_000, cycles + mhz * 50_000
        stamp, cycles = stamp + 10**8, 7
    return out


def build(root, battery=310, zones=None, layers=(LAYER,), gpu=((304, 5),)):
    """Monta a árvore e devolve o ambiente para o coletor. O estado do dumpsys fica em estado.json."""
    for first, (low, high) in FREQ.items():
        base = f"/sys/devices/system/cpu/cpufreq/policy{first}"
        for leaf, value in (("scaling_cur_freq", low), ("cpuinfo_cur_freq", low - 100), ("scaling_max_freq", high), ("schedutil/rampup_us", 0)):
            put(root, f"{base}/{leaf}", value)
    for leaf, value in (("target_freq", 305000000), ("cur_freq", 305000000), ("max_freq", 587000000), ("gpu_load", 42)):
        put(root, f"/sys/class/devfreq/3d00000.gpu/{leaf}", value)
    psi = "some avg10=0.10 avg60=0.20 avg300=0.30 total={}\nfull avg10=0.00 avg60=0.00 avg300=0.00 total={}"
    for name, some, full in (("cpu", 1000, 0), ("memory", 50, 7), ("io", 90, 11)):
        put(root, f"/proc/pressure/{name}", psi.format(some, full))
    put(root, "/proc/vmstat", "nr_free_pages 100\npgfault 5\npgmajfault 12\nworkingset_refault_anon 3\nworkingset_refault_file 4\npswpin 8\npswpout 9")
    row = "{:<42} {:>12} {:>12}".format
    put(root, "/sys/kernel/debug/interconnect/interconnect_summary", "\n".join((
        " node                                  tag          avg         peak", "-" * 68, row("ebi", 1000, 6220000),
        "  {:<27} {:>12} {:>12} {:>12}".format("3d00000.gpu", 0, 0, 6220000), row("epss_l3_slave", 0, 42393600))))
    zones = zones or {"cpu0-thermal": 45000, "cpu7-top-thermal": 52000, "gpu-top-thermal": 50000, "aoss0-thermal": 40000}
    for n, (name, value) in enumerate(zones.items()):
        put(root, f"/sys/class/thermal/thermal_zone{n}/type", name)
        put(root, f"/sys/class/thermal/thermal_zone{n}/temp", value)
    for n, name in enumerate(("cpufreq-cpu0", "devfreq-3d00000.gpu")):
        put(root, f"/sys/class/thermal/cooling_device{n}/type", name)
        put(root, f"/sys/class/thermal/cooling_device{n}/cur_state", 0)
    supply = "/sys/class/power_supply"
    put(root, f"{supply}/max77705-charger/type", "USB")
    put(root, f"{supply}/fone/type", "Battery")
    put(root, f"{supply}/fone/scope", "Device")
    for leaf, value in (("type", "Battery"), ("temp", battery), ("current_now", -512000), ("voltage_now", 4012000), ("capacity", 81)):
        put(root, f"{supply}/max170xx_battery/{leaf}", value)
    put(root, "/proc/701/stat", "701 (surfaceflinger) S 1 701 0 0 -1 0 0 0 0 0 250 150 0 0 -8 -8 20 0 300")
    put(root, "/proc/sys/kernel/sched_pelt_multiplier", 1)
    put(root, "/sys/module/msm/parameters/bw_boost", "N")
    (root / "gpu-stream").write_bytes(gpu_stream(gpu))
    tools = root / "bin"
    tools.mkdir()
    for name, text in (("dumpsys", DUMPSYS), ("am", '#!/bin/sh\necho "$@" >> "$FAKE_LOG"\n')):
        (tools / name).write_text(text)
        (tools / name).chmod(stat.S_IRWXU)
    return {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "FAKE_STATE": str(root / "estado.json"), "FAKE_LOG": str(root / "am.log")}


def compile_sampler(out):
    """Compila o coletor para esta máquina, com ASan e UBSan."""
    import subprocess

    source = Path(__file__).resolve().parent.parent / "tools/soc_sampler.c"
    subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-Wno-format-truncation",
                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", str(out), str(source)], check=True)  # fmt: skip
