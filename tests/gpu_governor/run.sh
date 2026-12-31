#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Roda no host o governador da GPU, tirado do kernel, com os degraus do DTS e um TrustZone de
# mentira. O verdadeiro é fechado: aqui se prova o que o kernel faz com qualquer resposta dele.
# Depois mostra quanto o piso de carga custa em jogo, supondo que o TrustZone nunca pede mais que
# o menor degrau. Precisa de gcc com ASan e UBSan.
#
# uso: tests/gpu_governor/run.sh <kernel/mainline/sm8250>
set -euo pipefail

kernel=${1:?uso: $0 <kernel/mainline/sm8250>}
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

python3 -I - "$kernel" "$tmp" <<'PY'
import re
import sys

kernel, out = sys.argv[1:]
source = open(f"{kernel}/drivers/devfreq/governor_adreno_tz.c", encoding="utf-8").read()
code = [re.search(pattern, source, re.S | re.M) for pattern in (
    r"^static unsigned int busy_percent_max = \d+;", r"^static unsigned long adreno_tz_min_freq\(.*?^}")]  # fmt: skip
if None in code:
    sys.exit("o governador não tem o limite ajustável")
open(f"{out}/governor.h", "w", encoding="utf-8").write("\n".join(m.group(0) for m in code) + "\n")

dts = open(f"{kernel}/arch/arm64/boot/dts/qcom/sm8250.dtsi", encoding="utf-8").read()
table = re.search(r"gpu_opp_table: opp-table \{(.*?)\n\t\t\t\};", dts, re.S).group(1)
opps = re.findall(r"opp-hz = /bits/ 64 <(\d+)>;.*?opp-supported-hw = <(0x[0-9a-f]+)>;", table, re.S)
if len(opps) != table.count("opp-hz"):
    sys.exit("há degrau da GPU sem a máscara do fusível")
rows = "".join(f"\t{{ {hz}UL, {mask} }},\n" for hz, mask in sorted(opps, key=lambda o: int(o[0])))
open(f"{out}/opps.h", "w", encoding="utf-8").write(f"static const struct {{ unsigned long hz; unsigned int bins; }} opps[] = {{\n{rows}}};\n")
PY
build() {
    gcc -std=gnu11 -O1 -g -Wall -Wextra -Werror -fsanitize=undefined,address -fno-sanitize-recover=all "$@"
}

# O governador inteiro, com os #include do kernel apontando para stubs.h. O errno.h é o do sistema.
mkdir -p "$tmp/inc/linux/devfreq" "$tmp/inc/linux/firmware/qcom"
for header in devfreq devfreq-governor devfreq/governor_adreno_tz firmware/qcom/qcom_scm math64 moduleparam of spinlock; do
    ln -s "$here/stubs.h" "$tmp/inc/linux/$header.h"
done
cp "$kernel/drivers/devfreq/governor_adreno_tz.c" "$tmp/"
build -Wno-unused-parameter -Wno-sign-compare -Wno-missing-field-initializers -Wno-format -I"$tmp/inc" -I"$tmp" -I"$here" \
    "$here/governor_test.c" -o "$tmp/governador"
"$tmp/governador"
echo
build -I"$tmp" "$here/floor_test.c" -o "$tmp/piso"
"$tmp/piso"
