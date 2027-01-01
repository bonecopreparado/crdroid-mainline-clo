#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Testa no host como o r8q grava as cópias da EFS do modem.
#
#   tests/sahara/run.sh <device/samsung/r8q>
#
# Usa a árvore como está: rode antes e depois de aplicar a série. Precisa de gcc com
# ASan e UBSan. Não usa rede, não abre partições e não fala com aparelho nenhum.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source=$(realpath "$1/sahara/sdx55_sahara.c")
out=$(mktemp -d)
trap 'rm -r "$out"' EXIT

call='HANDLE_EFS_DEBUG=handle_efs_debug'
# O original recebe também o buffer de transferência.
if grep -q 'uint64_t table_len, uint8_t \*xfer_buf' "$source"; then
    call='HANDLE_EFS_DEBUG(f, b, a, l)=handle_efs_debug(f, b, a, l, (uint8_t[SAHARA_TX_CHUNK_SIZE]){ 0 })'
fi
gcc -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined "-DSAHARA_SOURCE=\"$source\"" \
    "-D$call" -o "$out/teste" "$here/efs_sync_test.c" -lpthread
"$out/teste"
