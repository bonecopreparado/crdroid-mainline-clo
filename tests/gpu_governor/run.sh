#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Roda no host o governador da GPU, tirado do kernel, com os degraus do DTS e um TrustZone de
# mentira. O verdadeiro é fechado: aqui se prova o que o kernel faz com qualquer resposta dele.
# Depois mostra quanto o piso de carga custa em jogo, supondo que o TrustZone nunca pede mais que
# o menor degrau. Se a árvore tem os grupos gpu-bandwidth ou gpu-turbo, testa a lógica deles também.
# Precisa de gcc com ASan e UBSan.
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

# As funções dos grupos opcionais. Um grupo ausente fica de fora, sem erro.
devfreq = open(f"{kernel}/drivers/gpu/drm/msm/msm_gpu_devfreq.c", encoding="utf-8").read()
gmu = open(f"{kernel}/drivers/gpu/drm/msm/adreno/a6xx_gmu.c", encoding="utf-8").read()


def function(name):
    found = re.search(rf"^(?:static )?(?:bool|void|ssize_t) {name}\(.*?^}}$", devfreq, re.S | re.M)
    if not found:
        sys.exit(f"o grupo está na árvore, mas falta {name}")
    return found.group(0)


parts = []
if "static bool bw_boost;" in devfreq:
    parts += ["#define HAS_BANDWIDTH", *re.findall(r"^#define BW_BUSY_\w+\t.*$", devfreq, re.M),
              *map(function, ("msm_devfreq_saturated", "msm_devfreq_vote_bw", "msm_devfreq_update_bw"))]  # fmt: skip
if "static DEVICE_ATTR_RW(turbo);" in devfreq:
    start = re.search(r"\tgmu->current_perf_index = gmu->nr_gpu_freqs - 1;\n\twhile .*?;\n", gmu, re.S).group(0)
    parts += ["#define HAS_TURBO", *map(function, ("msm_devfreq_set_turbo", "turbo_show", "turbo_store", "msm_devfreq_leave_turbo")),
              f"static void first_index(struct a6xx_gmu *gmu, struct msm_gpu *gpu)\n{{\n{start}}}"]  # fmt: skip
if parts:
    open(f"{out}/msm.h", "w", encoding="utf-8").write("\n".join(parts) + "\n")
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
echo
if [ -f "$tmp/msm.h" ]; then
    # Só um dos dois grupos pode estar na árvore, e aí parte do teste fica sem uso.
    build -Wno-unused-parameter -Wno-sign-compare -Wno-unused-function -I"$tmp" "$here/devfreq_test.c" -o "$tmp/grupos"
    "$tmp/grupos"
else
    echo "Sem os grupos gpu-bandwidth e gpu-turbo nesta árvore."
fi
