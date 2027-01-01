#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Roda o perfil de dicas do r8q no HintManager do Power HAL, no host.
#
# uso: tests/power_hints/run.sh <hardware/google/pixel> <device/samsung/r8q>
#
# Precisa de clang, libjsoncpp-dev, android-libbase-dev e android-libutils-dev.
set -euo pipefail

pixel=${1:?uso: $0 <hardware/google/pixel> <device/samsung/r8q>}
device=${2:?uso: $0 <hardware/google/pixel> <device/samsung/r8q>}
here=$(cd "$(dirname "$0")" && pwd)
src=$pixel/power-libperfmgr/libperfmgr
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/inc/processgroup" "$tmp/obj"
cat >"$tmp/inc/processgroup/processgroup.h" <<'H'
#pragma once
#include <string>
#include <vector>
inline bool SetTaskProfiles(int, const std::vector<std::string>&) { return true; }
H
# O aconfig gera isto na build. Nenhuma dica do r8q usa uma flag.
cat >"$tmp/inc/powerhal_flags.h" <<'H'
#pragma once
#include <memory>
#include <optional>
namespace powerhal::flags {
struct flag_provider_interface {
    virtual ~flag_provider_interface() = default;
    virtual bool test_flag() { return false; }
    virtual bool gpu_load_up_for_blurs() { return false; }
    virtual bool ramp_down_sf_prefer_high_cap() { return false; }
    virtual bool chrome_profile_bypass_hboost_severe_jank_level() { return false; }
};
inline std::unique_ptr<flag_provider_interface> provider_ = std::make_unique<flag_provider_interface>();
inline bool test_flag() { return provider_->test_flag(); }
inline bool gpu_load_up_for_blurs() { return provider_->gpu_load_up_for_blurs(); }
inline bool ramp_down_sf_prefer_high_cap() { return provider_->ramp_down_sf_prefer_high_cap(); }
inline bool chrome_profile_bypass_hboost_severe_jank_level() {
    return provider_->chrome_profile_bypass_hboost_severe_jank_level();
}
}  // namespace powerhal::flags
H

# A libc++ do Android traz cstdint e memory por outros cabeçalhos. A do host, não.
flags=(-std=c++20 -O1 -g -w -include cstdint -include memory -I"$tmp/inc" -I"$src/include" -I/usr/include/android -I/usr/include/jsoncpp)
pids=()
for f in "$src"/*.cc "$here/hints_test.cpp"; do
    "${CXX:-clang++}" "${flags[@]}" -c "$f" -o "$tmp/obj/$(basename "$f").o" &
    pids+=($!)
done
status=0
for p in "${pids[@]}"; do wait "$p" || status=1; done
[ "$status" = 0 ] || exit 1
lib=/usr/lib/$(gcc -print-multiarch)/android
"${CXX:-clang++}" "$tmp"/obj/*.o -L"$lib" -Wl,-rpath,"$lib" -lbase -lutils -lcutils -llog -ljsoncpp -lpthread -o "$tmp/teste"

# O teste usa o arquivo do aparelho. Só o caminho do nó muda.
node=$tmp/cpu.uclamp.min
echo 0 >"$node"
python3 -I - "$device/configs/power/powerhint.json" "$tmp/powerhint.json" "$node" <<'P'
import json, sys
config = json.load(open(sys.argv[1]))
assert [n["Paths"] for n in config["Nodes"]] == [["/dev/cpuctl/top-app/cpu.uclamp.min"]], "o teste só conhece um nó"
config["Nodes"][0]["Paths"] = [sys.argv[3]]
json.dump(config, open(sys.argv[2], "w"))
P
"$tmp/teste" "$tmp/powerhint.json" "$node"
