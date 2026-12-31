#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Testa o ponto turbo da GPU em um aparelho de laboratório e diz até onde ele chegou.

    tools/oc_lab.py --alias r8q-a --unit r8q-a.json --source <kernel> --check r8q-gpu-check \\
        --minutes 10 --ambient 24 --out ~/r8q-oc

Pede uma build do perfil oc-lab, shell root e o programa r8q-gpu-check, que sai de "m r8q-gpu-check".
O --unit vem de tools/soc_map.py, deste mesmo aparelho. Um ponto por vez: o que está na tabela da build.

  1. tools/gpu_opp.py examina o ponto com os dados da unidade. Se não aprovar, nada é ligado.
  2. A prova de cálculo roda sem turbo. Se falhar aqui, o defeito não é do ponto novo.
  3. O coletor liga o turbo só durante o teste, com as paradas de segurança de sempre, e a prova
     roda junto. Ele devolve o ajuste em qualquer saída, e um reinício também devolve.
  4. A prova roda de novo sem turbo.

O rótulo sai dos dados:
  bloqueado    não passou do exame, ou o turbo não existe nesta build
  solicitado   o kernel pediu o relógio e o contador da GPU não confirmou
  observado    o contador confirmou, com todos os cálculos certos
  sustentado   observado em 90% da segunda metade de um teste de dez minutos ou mais, sem limitação
  instável     cálculo errado, erro da GPU, parada de segurança ou aparelho que não respondeu
O resultado vale para esta unidade e mais nenhuma. Nada fica ligado depois.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gpu_opp  # noqa: E402
from backup import inside_git  # noqa: E402
from bench import good_alias  # noqa: E402
from bench_sustained import REMOTE, column, gpu_errors, hottest, parse, throttled_at  # noqa: E402
from collect_logs import confirm, pick  # noqa: E402
from measure import Device, Failed  # noqa: E402

CHECK, TURBO = "/data/local/tmp/r8q-gpu-check", "/sys/bus/platform/devices/3d00000.gpu/turbo"
NEAR, LONG, SHARE = 0.98, 600, 0.9


def approve(args, unit):
    """O ponto turbo desta unidade, ou a razão de não testar."""
    source = gpu_opp.from_source(args.source)
    points = [p for p in unit["gpu"].get("points", []) if p["turbo"]]
    if len(points) != 1:
        raise Failed(f"a unidade tem {len(points)} pontos turbo, e o teste é de um por vez. Refaça o soc_map na build oc-lab")
    names = gpu_opp.level_names(args.source)
    level = next((n for n, v in names.items() if v == points[0]["level"]), None)
    if level is None:
        raise Failed(f"nível de tensão {points[0]['level']} fora da tabela do kernel")
    layers = gpu_opp.examine(source, unit, points[0]["hz"] // 10**6, level, names)
    state, code = gpu_opp.verdict(layers)
    if code:
        why = next((w for _, s, w in layers if s == "bloqueia"), None) or next(w for _, s, w in layers if s == "falta")
        raise Failed(f"{points[0]['hz'] // 10**6} MHz: {state}. {why}")
    return points[0]["hz"], level


def prove(device, seconds):
    """(certo, última linha) da prova de cálculo."""
    code, out, late = device.run(["shell", f"{CHECK} {seconds}"], seconds + 90)
    lines = out.decode("utf-8", "replace").strip().splitlines()
    return not late and code == 0, "não respondeu" if late else (lines[-1] if lines else f"saiu com {code}")


def label(hz, data, right, errors):
    """(rótulo, motivo) a partir do que foi medido."""
    if not right:
        return "instável", "a prova de cálculo falhou ou não respondeu"
    if errors:
        return "instável", f"{errors} erro(s) da GPU no log do kernel"
    if data["abort"] or not data["ended"]:
        return "instável", data["abort"] or "o coletor não chegou ao fim"
    asked, on = dict(column(data, "gpu_cur")), dict(column(data, "gpu_on"))
    seen = {t: v for t, v in column(data, "gpu_real") if on.get(t, 0) >= 50}
    if hz not in asked.values():
        return "bloqueado", f"o kernel não chegou a pedir {hz // 10**6} MHz. Veja o teto por calor em gpu_max"
    good = {t for t, v in seen.items() if v >= NEAR * hz}
    if not good:
        best = max(seen.values(), default=0)
        return "solicitado", f"o contador da GPU chegou a {best // 10**6} MHz" if best else "o contador da GPU não respondeu"
    late = [t for t in seen if t >= data["seconds"] / 2]
    share = sum(t in good for t in late) / len(late) if late else 0
    if data["seconds"] >= LONG and share >= SHARE and throttled_at(data) is None:
        return "sustentado", f"{100 * share:.0f}% da segunda metade"
    return "observado", f"{100 * share:.0f}% da segunda metade de {data['seconds'] / 60:.0f} min" + ("" if throttled_at(data) is None else ", com limitação por calor")


def run(args):
    if not good_alias(args.alias):
        raise Failed("o apelido leva só letras minúsculas, números e hífen, e não pode parecer um número de série")
    unit = json.loads(args.unit.read_text(encoding="utf-8"))
    if unit.get("device_alias") != args.alias:
        raise Failed(f"{args.unit} é do aparelho {unit.get('device_alias')}, não de {args.alias}. Dados de outra unidade não valem")
    if inside_git(args.out):
        raise Failed("a pasta fica dentro de um repositório Git. Use outra")
    hz, level = approve(args, unit)
    out = args.out / f"{args.alias}-{hz // 10**6}mhz-{args.run:02d}"
    if out.exists():
        raise Failed(f"{out} já existe. Use outro --run")
    device = Device(args.adb, pick(args.adb, args.serial)[0])
    model = confirm(device, args.yes, f"testar a GPU a {hz // 10**6} MHz")
    if unit.get("model") and unit["model"] != model:
        raise Failed("o modelo não é o do arquivo da unidade")
    if device.run(["shell", f"cat {TURBO}"], 20)[1].strip() != b"0":
        raise Failed("não li 0 em turbo. Esta build não é a do perfil oc-lab, falta root ou o turbo já está ligado: reinicie")
    seconds, data, session = round(args.minutes * 60), None, "0"
    with tempfile.TemporaryDirectory(prefix="r8q-oc-") as tmp:
        sampler = Path(tmp) / "sampler"
        subprocess.run([args.cc, "-static", "-O2", "-o", sampler, Path(__file__).with_name("soc_sampler.c")], check=True)
        for local, remote in ((sampler, REMOTE), (args.check, CHECK)):
            code, text, late = device.run(["push", str(local), remote], 60)
            if late or code:
                raise Failed("adb push: " + text.decode("utf-8", "replace").strip()[-200:])
    device.shell(f"chmod 755 {REMOTE} {CHECK}")
    begin, before = device.temperature(), gpu_errors(device)
    good, line = prove(device, args.baseline)
    print(f"sem turbo: {line}")
    if not good:
        raise Failed("a prova falhou sem turbo. O problema não é do ponto novo, e nada foi ligado")
    print(f"{hz // 10**6} MHz em {level} por {args.minutes:g} min. Ctrl+C também devolve o ajuste")
    try:
        device.shell(f"rm -f {REMOTE}.txt; setsid {REMOTE} --seconds {seconds + 5} --set gpu-turbo=1 > {REMOTE}.txt 2>&1 < /dev/null &")
        time.sleep(args.settle)
        right, line = prove(device, seconds)
        print(f"com turbo: {line}")
        device.run(["shell", "pkill -TERM -f r8q-soc-sampler" if not right else "true"], 20)
        deadline = time.monotonic() + args.grace
        raw = ""
        while time.monotonic() < deadline and "\nZ " not in raw:
            time.sleep(args.settle)
            raw = device.run(["shell", f"cat {REMOTE}.txt"], 60)[1].decode("utf-8", "replace")
        data = parse(raw)
    finally:
        # O coletor já devolveu. Isto cobre o caso de ele ter morrido.
        device.run(["shell", f"pkill -TERM -f r8q-soc-sampler; echo 0 > {TURBO}"], 20)
        session = device.run(["shell", f"cat {TURBO}"], 20)[1].decode("utf-8", "replace").strip()
    after = gpu_errors(device)
    again, last = prove(device, args.baseline)
    print(f"de volta, sem turbo: {last}")
    errors = None if before is None or after is None else max(0, after - before)
    verdict, why = label(hz, data, right and again, errors)
    real = [v for _, v in column(data, "gpu_real")]
    result = {
        "schema": 1, "device_alias": args.alias, "model": model, "mhz": hz // 10**6, "level": level, "label": verdict, "why": why, "minutes": round(data["seconds"] / 60, 2),
        "ambient_c": args.ambient, "start_temp_c": begin, "end_temp_c": device.temperature(), "requested_mhz": sorted({v // 10**6 for _, v in column(data, "gpu_cur")}),
        "observed_mhz_max": max(real) // 10**6 if real else None, "gpu_errors": errors, "first_throttle_s": throttled_at(data),
        "gpu_c_max": max((v for _, v in hottest(data, "tz_gpu")), default=None), "turbo_after": session, "check": line, "check_after": last,
    }  # fmt: skip
    out.mkdir(parents=True)
    (out / "bruto.txt").write_text(raw, encoding="utf-8")
    (out / "resultado.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    device.run(["shell", f"rm -f {REMOTE} {REMOTE}.txt {CHECK}"], 20)
    print(f"{hz // 10**6} MHz no aparelho {args.alias}: {verdict} ({why})\n{out / 'resultado.json'}")
    if session != "0":
        print("AVISO o turbo não voltou a 0. Reinicie o aparelho agora", file=sys.stderr)
        return 1
    return 0 if verdict in ("observado", "sustentado") else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alias", required=True)
    ap.add_argument("--unit", type=Path, required=True)
    ap.add_argument("--source", type=Path, required=True, help="kernel/mainline/sm8250 com o perfil oc-lab aplicado")
    ap.add_argument("--check", type=Path, required=True, help="programa r8q-gpu-check compilado pela ROM")
    ap.add_argument("--ambient", type=float, required=True, help="temperatura do ambiente, em °C")
    ap.add_argument("--minutes", type=float, default=2, help="comece com 2 e só depois passe para 10")
    ap.add_argument("--run", type=int, default=1)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--baseline", type=int, default=30, help="segundos da prova sem turbo, antes e depois")
    ap.add_argument("--adb", default="adb")
    ap.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    ap.add_argument("--serial")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--settle", type=float, default=2, help=argparse.SUPPRESS)
    ap.add_argument("--grace", type=float, default=60, help=argparse.SUPPRESS)
    args = ap.parse_args()
    try:
        return run(args)
    except (Failed, gpu_opp.Invalid, OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        print(f"ERRO  {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
