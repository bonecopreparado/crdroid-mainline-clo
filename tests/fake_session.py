# SPDX-License-Identifier: Apache-2.0
"""Sessões inventadas para provar tools/bench_sustained.py. Não descrevem nenhum r8q.

    python3 tests/fake_session.py PASTA    # três pares de 30 minutos, prontos para o report

O modelo é grosseiro de propósito: a GPU esquenta, o kernel baixa o relógio e o FPS cai junto.
"""
import json
import random
import sys
from pathlib import Path

COLUMNS = ("cpu7_req cpu7_hw gpu_cur gpu_max batt_dc batt_ua batt_uv batt_pct tz_gpu-top-thermal tz_cpu7-top-thermal cool_devfreq-3d00000.gpu gpu_real gpu_on").split()


def raw(seed, minutes=30, cap=60, throttle=600, hot_mhz=490, abort="", ended=True, gap=0, real=999):
    """O texto que o coletor teria gravado. real é quanto do relógio pedido a GPU entrega, por mil."""
    draw, base, end = random.Random(seed), 10**12, minutes * 60
    out, t, now = [f"C {' '.join(COLUMNS)}", f"T {base} 0"], 0.0, 0
    for second in range(end + 1):
        hot = throttle is not None and second >= throttle
        gpu = (hot_mhz if hot else 587) * 10**6
        soc = min(88, 45 + second / 12) * 1000 + draw.randint(-400, 400)
        out.append(f"S {base + second * 10**9} 2841600 {2841600 if second < 900 else 2265600} {gpu} {gpu} {300 + second // 20} -{900000 + gpu // 1000} "
                   f"4000000 {90 - second // 60} {soc:.0f} {soc - 3000:.0f} {int(hot)} {gpu * real // 1000} 97")  # fmt: skip
        fps = cap if not hot else cap * hot_mhz / 587
        while now < second + 1:
            t = now
            step = 1 / fps * draw.choice((1, 1, 1, 1, 1, 1, 1, 1.02, 0.98)) + (0.05 if draw.random() < 0.002 else 0)
            now = t + step
            if not gap or not 100 < now < 100 + gap:
                out.append(f"F {base + int(t * 1e9)} {base + int(now * 1e9)}")
        if gap and second == 100 + gap:
            out.append(f"G {base + 100 * 10**9} {base + (100 + gap) * 10**9}")
    if abort:
        out.append(f"A {base + end * 10**9} {abort}")
    out.append(f"R 4100000 9200000 5200 {end * 10**6}")
    return "\n".join(out + ([f"Z {base + end * 10**9}"] if ended else [])) + "\n"


def write(folder, profile, run, position, text, **session):
    place = folder / f"sustained-jogo-{run:03d}-{profile}"
    place.mkdir(parents=True)
    (place / "bruto.txt").write_text(text, encoding="utf-8")
    base = dict(schema=1, build_sha="a" * 12 if profile.startswith("reference") else "b" * 12, profile=profile, device_alias="r8q-x", scenario="sustained-jogo",
                run=run, position=position, refresh_hz=60, ambient_c=24.0, start_temp_c=30.0, end_temp_c=39.0, cooling="nenhuma", options=[], minutes=30,
                gpu_errors=0, synthetic=True, app_version="1.0", resolution="1080x2400", brightness="128", power_source="bateria", battery_pct="90")  # fmt: skip
    (place / "sessao.json").write_text(json.dumps({**base, **session}), encoding="utf-8")


def pairs(folder, count=3, candidate="extreme-sustained", minutes=30):
    for run in range(1, count + 1):
        write(folder, "reference", run, 2 - run % 2, raw(run, minutes, throttle=minutes * 20, hot_mhz=441))
        write(folder, candidate, run, 1 + run % 2, raw(100 + run, minutes, throttle=minutes * 30, hot_mhz=490))


if __name__ == "__main__":
    pairs(Path(sys.argv[1]))
