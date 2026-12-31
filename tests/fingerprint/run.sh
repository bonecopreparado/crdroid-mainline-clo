#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Compila o serviço da digital do r8q no host e confere o bloqueio por tentativas, uma vez com os
# detectores de memória e outra com o de corridas entre threads.
#
# uso: tests/fingerprint/run.sh <checkout de device/samsung/r8q>
set -euo pipefail

src=$(cd "${1:?uso: $0 <checkout de device/samsung/r8q>}/fingerprint" && pwd)
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Cada cabeçalho que o serviço inclui aponta para o mesmo substituto.
sed -n 's/^#include <\(\(aidl\|android-base\|hardware\|util\)\/.*\|fingerprint\.sysprop\.h\)>$/\1/p' "$src"/*.cpp "$src"/*.h | sort -u |
    while read -r header; do
        mkdir -p "$tmp/$(dirname "$header")"
        printf '#include "%s/android_stub.h"\n' "$here" >"$tmp/$header"
    done

status=0
for check in address,undefined thread; do
    echo "== $check"
    flags=(-std=gnu++20 -g -O1 -Wall -Wextra -Werror -Wno-missing-field-initializers -fsanitize="$check" -fno-sanitize-recover=undefined -I"$tmp" -I"$here")
    "${CXX:-g++}" "${flags[@]}" -shared -fPIC "$here/fake_bauth.cpp" -o "$tmp/libbauthserver.so"
    "${CXX:-g++}" "${flags[@]}" -I"$src" "$here/lockout_test.cpp" "$src"/{CancellationSignal,Fingerprint,LegacyHAL,LockoutTracker,Session}.cpp \
        -L"$tmp" -lbauthserver -Wl,-rpath,"$tmp" -pthread -o "$tmp/teste"
    "$tmp/teste" || status=1
done
exit $status
