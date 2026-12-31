#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Compila o Power HAL padrão no host e confere o que ele declara.
#
# uso: tests/power_hal/run.sh <checkout de hardware/interfaces>
set -euo pipefail

src=${1:?uso: $0 <checkout de hardware/interfaces>}
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Cada cabeçalho que o HAL inclui aponta para o mesmo substituto.
for h in aidl/android/hardware/power/{BnPower,BnPowerHintSession,SessionHint,SessionMode,SessionTag,WorkDuration}.h \
         android/binder_auto_utils.h; do
    mkdir -p "$tmp/$(dirname "$h")"
    printf '#include "%s/power_aidl_stub.h"\n' "$here" >"$tmp/$h"
done
mkdir -p "$tmp/android-base" "$tmp/fmq"
cat >"$tmp/android-base/logging.h" <<'H'
#pragma once
#include <ostream>
#include <streambuf>
inline std::ostream& nolog() { static std::ostream s(nullptr); return s; }
#define LOG(severity) nolog()
H
cat >"$tmp/fmq/AidlMessageQueue.h" <<'H'
#pragma once
#include "aidl/android/hardware/power/BnPower.h"
namespace android {
template <class T, class F>
struct AidlMessageQueue {
    AidlMessageQueue(int, bool) {}
    bool readBlocking(T*, int, int64_t) { return false; }
    aidl::android::hardware::common::fmq::MQDescriptor<T, F> dupeDesc() { return {}; }
};
}  // namespace android
H
: >"$tmp/fmq/EventFlag.h"

"${CXX:-clang++}" -std=c++20 -Wall -Wextra -Werror -Wno-unused-parameter -Wno-missing-field-initializers \
    -fsanitize=address,undefined -I"$tmp" -I"$src/power/aidl/default" \
    "$here/power_hal_test.cpp" "$src/power/aidl/default/Power.cpp" \
    "$src/power/aidl/default/PowerHintSession.cpp" -o "$tmp/teste"
"$tmp/teste"
