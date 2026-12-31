#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Testa o cache de shaders do Mesa com o cache EGL do Android, no host.
#
#   tests/shader_cache/run.sh <external/mesa> <frameworks/native> <saída>
#
# Usa as árvores como estão: rode antes e depois de aplicar o grupo shader-cache.
# Precisa de clang com Scudo e ASan, meson, ninja, python3-mako e zlib. Não usa rede.
# Saída 0: todo shader voltou certo no modo multifile, e nenhum trocado no padrão.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
mesa=$(realpath "$1") native=$(realpath "$2") out=$(realpath -m "$3")
mkdir -p "$out"

if [ ! -f "$out/mesa/build.ninja" ]; then
    # Só as bibliotecas de apoio. O zlib é o compressor que a build Android usa.
    (cd "$mesa" && meson setup "$out/mesa" . -Dgallium-drivers= -Dvulkan-drivers= -Dplatforms= \
        -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dopengl=false -Dgles1=disabled -Dgles2=disabled \
        -Dllvm=disabled -Dzstd=disabled -Dvalgrind=disabled -Dshader-cache=enabled -Dbuildtype=release) > "$out/meson.log"
fi
libs=(src/util/libmesa_util.a src/util/blake3/libblake3.a src/c11/impl/libmesa_util_c11.a src/util/libparson.a src/util/libmesa_util_simd.a)
ninja -C "$out/mesa" "${libs[@]}" > "$out/ninja.log" || { tail -n 20 "$out/ninja.log"; exit 1; }
mapfile -t defs < <(ninja -C "$out/mesa" -t commands src/util/libmesa_util.a.p/disk_cache.c.o | tail -n 1 |
    python3 -c 'import shlex, sys; print("\n".join(a for a in shlex.split(sys.stdin.read()) if a.startswith("-D")))')

# Os #include que não existem no host apontam todos para stubs.h.
stubs=$out/include
for header in android-base/properties.h android-base/thread_annotations.h cutils/properties.h log/log.h \
    utils/JenkinsHash.h utils/Trace.h com_android_graphics_egl_flags.h; do
    mkdir -p "$stubs/$(dirname "$header")"
    ln -sfn "$here/stubs.h" "$stubs/$header"
done

egl=$native/opengl/libs/EGL
inc=(-I"$stubs" -I"$egl" -I"$native/opengl/include" -I"$mesa/src" -I"$mesa/include" -I"$out/mesa/src" -I"$mesa/src/util")
build() {
    local dir=$out/$1 san=-fsanitize=$2 f
    mkdir -p "$dir"
    # A ARM usa char sem sinal.
    for f in "$here/main.cpp" "$egl/MultifileBlobCache.cpp" "$egl/FileBlobCache.cpp" "$egl/BlobCache.cpp"; do
        clang++ "$san" -g -O1 -std=c++20 -funsigned-char -w "${defs[@]}" -DEGL_NO_PLATFORM_SPECIFIC_TYPES "${inc[@]}" \
            -c -o "$dir/$(basename "$f").o" "$f"
    done
    clang "$san" -g -O1 -std=gnu11 -w "${defs[@]}" "${inc[@]}" -c -o "$dir/disk_cache.o" "$mesa/src/util/disk_cache.c"
    clang++ "$san" -o "$dir/teste" "$dir"/*.o -Wl,-z,muldefs -Wl,--start-group "${libs[@]/#/$out/mesa/}" -Wl,--end-group -lz -lpthread
}
build scudo scudo & a=$!
build asan address,undefined & b=$!
wait "$a"
wait "$b"

status=0
run() {
    local cache
    cache=$(mktemp -d "$out/cache.XXXXXX")
    echo "== $1"
    HOME=$cache ASAN_OPTIONS=detect_leaks=0 "$out/$1/teste" "$2" "$cache" || status=1
    rm -r "$cache"
}
run scudo monolítico   # Scudo é o alocador do Android
run scudo multifile
run asan multifile
exit $status
