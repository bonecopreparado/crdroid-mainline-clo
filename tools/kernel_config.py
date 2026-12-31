#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reproduz a .config que o build da ROM gera e explica cada símbolo pedido.

O crDroid não junta os fragmentos de uma vez. Em build/tasks/kernel.mk,
`make-kernel-config` copia o defconfig, roda `olddefconfig` e repete
`merge_config.sh -m` seguido de `olddefconfig` para cada fragmento. A ordem e o
`olddefconfig` intermediário mudam o resultado, então este script faz o mesmo e
guarda uma cópia da .config depois de cada passo.

Uso típico, na raiz do checkout Android:
  kernel_config.py generate --workspace . --out /tmp/r8q-config
Fora do checkout, informe cada árvore:
  kernel_config.py generate --kernel K --device D --mainline-configs M \
      --android-configs A --out DIR [--extra fragmento.config]
Verificação da .config contra a política do projeto:
  kernel_config.py check --config DIR/.config --policy research/kernel-policy.json
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SET_RE = re.compile(r"^CONFIG_([A-Za-z0-9_]+)=(.*)$")
UNSET_RE = re.compile(r"^# CONFIG_([A-Za-z0-9_]+) is not set$")
DEF_RE = re.compile(r"^\s*(?:menu)?config\s+([A-Za-z0-9_]+)\s*$")


def parse_config(path):
    """Lê uma .config ou fragmento. Ausente e `is not set` valem 'n'."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = SET_RE.match(line.strip())
        if m:
            out[m.group(1)] = m.group(2)
            continue
        m = UNSET_RE.match(line.strip())
        if m:
            out[m.group(1)] = "n"
    return out


def kconfig_symbols(kernel):
    """Devolve {símbolo: transitional?} de todos os Kconfig da árvore."""
    symbols = {}
    for root, dirs, files in os.walk(kernel):
        dirs[:] = [d for d in dirs if d not in (".git", "Documentation", "out")]
        for name in files:
            if not name.startswith("Kconfig"):
                continue
            current = None
            text = Path(root, name).read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                m = DEF_RE.match(line)
                if m:
                    current = m.group(1)
                    symbols.setdefault(current, False)
                elif current and line.strip() == "transitional":
                    symbols[current] = True
    return symbols


def board_fragments(device):
    """Extrai TARGET_KERNEL_CONFIG e TARGET_KERNEL_CONFIG_EXT do BoardConfig.mk.

    O que está dentro de um ifeq fica de fora: é o fragmento da variante de laboratório.
    """
    text = re.sub(r"\\\n", " ", Path(device, "BoardConfig.mk").read_text(encoding="utf-8"))
    found, depth = {}, 0
    for line in text.splitlines():
        if re.match(r"\s*(ifeq|ifneq|ifdef|ifndef)\b", line):
            depth += 1
        elif re.match(r"\s*endif\b", line):
            depth -= 1
        elif not depth and (m := re.match(r"(TARGET_KERNEL_CONFIG(?:_EXT)?)\s*(\+=|:?=)\s*(.*)$", line)):
            found[m[1]] = (found.get(m[1], []) if m[2] == "+=" else []) + m[3].split()
    for var in ("TARGET_KERNEL_CONFIG", "TARGET_KERNEL_CONFIG_EXT"):
        if var not in found:
            raise SystemExit(f"{var} não encontrado em {device}/BoardConfig.mk")
    return found["TARGET_KERNEL_CONFIG"], found["TARGET_KERNEL_CONFIG_EXT"]


def resolve(entry, trees):
    for prefix, tree in trees:
        if entry.startswith(prefix):
            return Path(tree, entry[len(prefix):].lstrip("/"))
    raise SystemExit(f"não sei resolver o fragmento {entry}")


def run(cmd, log, **kw):
    with open(log, "a", encoding="utf-8") as fh:
        fh.write("$ " + " ".join(map(str, cmd)) + "\n")
        fh.flush()
        rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, check=False, **kw).returncode
    if rc:
        tail = "\n".join(Path(log).read_text(encoding="utf-8").splitlines()[-25:])
        raise SystemExit(f"falhou ({rc}): {' '.join(map(str, cmd))}\n{tail}")


def generate(args):
    if args.workspace:
        ws = Path(args.workspace)
        args.kernel = args.kernel or ws / "kernel/mainline/sm8250"
        args.device = args.device or ws / "device/samsung/r8q"
        args.mainline_configs = args.mainline_configs or ws / "kernel/mainline/configs"
        args.android_configs = args.android_configs or ws / "kernel/configs"
    for name in ("kernel", "device", "mainline_configs", "android_configs"):
        value = getattr(args, name)
        if not value or not Path(value).is_dir():
            raise SystemExit(f"diretório ausente: --{name.replace('_', '-')} {value}")
        setattr(args, name, Path(value).resolve())
    trees = [
        ("$(DEVICE_PATH)/", args.device),
        ("device/samsung/r8q/", args.device),
        ("kernel/mainline/configs/", args.mainline_configs),
        ("kernel/configs/", args.android_configs),
    ]
    base, ext = board_fragments(args.device)
    fragments = [(e, resolve(e, trees)) for e in ext]
    fragments += [(f"extra:{Path(e).name}", Path(e).resolve()) for e in args.extra]
    missing = [str(p) for _, p in fragments if not p.is_file()]
    if missing:
        raise SystemExit("fragmentos ausentes:\n  " + "\n  ".join(missing))

    out = Path(args.out).resolve()
    steps = out / "steps"
    steps.mkdir(parents=True, exist_ok=True)
    log = out / "kernel_config.log"
    log.write_text("", encoding="utf-8")
    make = ["make", "-C", str(args.kernel), f"O={out}", "ARCH=arm64", "LLVM=1", "LLVM_IAS=1",
            f"-j{args.jobs}", *args.make_arg]
    config = out / ".config"
    shutil.copyfile(args.kernel / "arch/arm64/configs" / base[0], config)
    run(make + ["olddefconfig"], log)
    shutil.copyfile(config, steps / "00-defconfig.config")
    history = [("defconfig", {}, parse_config(config))]
    for index, (label, path) in enumerate(fragments, 1):
        # O merge_config.sh grava arquivos temporários no diretório corrente.
        run([str(args.kernel / "scripts/kconfig/merge_config.sh"), "-m", "-O", str(out),
             str(config), str(path)], log, cwd=out)
        run(make + ["olddefconfig"], log)
        shutil.copyfile(config, steps / f"{index:02d}-{path.name}")
        history.append((label, parse_config(path), parse_config(config)))
        print(f"[{index:2d}/{len(fragments)}] {label}")

    rows = explain(history, kconfig_symbols(args.kernel))
    (out / "report.json").write_text(
        json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = {}
    for row in rows:
        summary[row["status"]] = summary.get(row["status"], 0) + 1
    print("resumo:", ", ".join(f"{k}={v}" for k, v in sorted(summary.items())))
    print(f"config final: {config}\nrelatório: {out / 'report.json'}")
    return 0


def explain(history, symbols):
    """Classifica cada pedido de fragmento pelo valor que sobrou no fim."""
    final = history[-1][2]
    rows = []
    for index, (label, wanted, after) in enumerate(history):
        for symbol, value in wanted.items():
            now, end = after.get(symbol, "n"), final.get(symbol, "n")
            row = dict(fragment=label, symbol=symbol, requested=value, after_step=now, final=end)
            if symbol not in symbols:
                row["status"] = "inexistente"
            elif symbols[symbol]:
                row["status"] = "transitional"
            elif now != value:
                row["status"] = "recusado"
            elif end != value:
                row["status"] = "sobreposto"
                for later, _, state in history[index + 1:]:
                    if state.get(symbol, "n") != value:
                        row["changed_by"] = later
                        break
            else:
                row["status"] = "aplicado"
            rows.append(row)
    return rows


def check(args):
    policy = json.loads(Path(args.policy).read_text(encoding="utf-8"))
    config = parse_config(args.config)
    rules = dict(policy["symbols"])
    if args.variant:
        if args.variant not in policy.get("variants", {}):
            raise SystemExit(f"variante desconhecida: {args.variant}")
        rules.update(policy["variants"][args.variant])
    for group in args.group:  # um grupo sem opção própria não tem regra
        rules.update(policy.get("groups", {}).get(group, {}))
    failures = 0
    for symbol, rule in sorted(rules.items()):
        allowed = rule["allowed"]
        actual = config.get(symbol, "n")
        ok = actual in allowed
        level = "ok" if ok else ("ERRO" if rule.get("level", "error") == "error" else "aviso")
        if not ok or args.verbose:
            print(f"{level:5} CONFIG_{symbol}={actual} (esperado {' ou '.join(allowed)}): {rule['why']}")
        failures += level == "ERRO"
    print(f"{'REPROVADO' if failures else 'APROVADO'}: {len(rules)} regras, {failures} erro(s)")
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    gen = sub.add_parser("generate", help="gera a .config como o build da ROM")
    gen.add_argument("--workspace", help="raiz do checkout Android")
    gen.add_argument("--kernel")
    gen.add_argument("--device")
    gen.add_argument("--mainline-configs")
    gen.add_argument("--android-configs")
    gen.add_argument("--out", required=True)
    gen.add_argument("--extra", action="append", default=[], help="fragmento aplicado depois dos da placa")
    gen.add_argument("--make-arg", action="append", default=[], help="argumento repassado ao make")
    gen.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    gen.set_defaults(func=generate)
    chk = sub.add_parser("check", help="verifica uma .config contra a política")
    chk.add_argument("--config", required=True)
    chk.add_argument("--policy", default=str(Path(__file__).resolve().parent.parent / "research" / "kernel-policy.json"))
    chk.add_argument("--variant", help="aplica também as regras desta variante, como lab")
    chk.add_argument("--group", action="append", default=[], help="aplica também as regras deste grupo da série")
    chk.add_argument("--verbose", action="store_true")
    chk.set_defaults(func=check)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
