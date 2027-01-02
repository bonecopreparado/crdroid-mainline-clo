#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Baixa LLVM, Rust e bindgen para compilar só o kernel, em uma pasta, sem root e sem mudar o sistema.
#
#   tools/get_toolchain.sh ~/r8q-llvm
#   R8Q_LLVM=~/r8q-llvm tools/build_kernel.sh ~/r8q-kernel
#
# Os três vêm do projeto original, em versão fixa e com SHA-256 conferido. O Rust é a mesma versão da
# ROM. O Clang não é: a ROM usa o do Google, que só sai de android.googlesource.com. Use este script
# quando aquele servidor não responder, e confira o resultado final com a etapa prebuilts do
# build_kernel.sh ou com o build da ROM.
#
# Baixa perto de 2 GB e deixa 1,8 GB na pasta. Um download que cai continua de onde parou.
set -euo pipefail

LLVM=22.1.8
RUST=1.93.1
RUST_DATE=2026-02-12
BINDGEN=0.72.1
LLVM_URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-$LLVM
RUST_URL=https://static.rust-lang.org/dist/$RUST_DATE
HOST=x86_64-unknown-linux-gnu
SUMS="df0e1ecf16caf3489a272a5eea4eec9b0d82878f6477fa309504f918a0006384  LLVM-$LLVM-Linux-X64.tar.xz
b9db2636f5a101c4cdaf46a26f8a0c8e4b5767ecdb02ae9c7ccc3ead577732bc  rustc-$RUST-$HOST.tar.xz
82c4e41268f1741e4eb68796aeb6ca5042406ae858dd56144155c4ef8d87d8b6  rust-std-$RUST-$HOST.tar.xz
dbf12e8fd2a245a6bdd9f6c8df267cb2c25b0c56866ee91d8321337df0a00ddb  cargo-$RUST-$HOST.tar.xz
7ade6b2ef03a3b7a614d54df6637a97d18144690bd49daab63bd4b22e0e6bac0  rust-src-$RUST.tar.xz"

die() {
    printf 'ERRO  %s\n' "$*" >&2
    exit 1
}

fetch() {
    local url=$1 name=$2 try
    if [ ! -f "$TMP/$name" ]; then
        for try in 1 2 3 4 5 6 7 8; do
            curl -fsSL --retry 2 -C - -o "$TMP/$name.parte" "$url/$name" && break
            [ "$try" -lt 8 ] || die "não baixei $name. Rode de novo para continuar"
            echo "      $name caiu, continuando"
            sleep 2
        done
        mv "$TMP/$name.parte" "$TMP/$name"
    fi
    if ! grep -F "  $name" <<<"$SUMS" | (cd "$TMP" && sha256sum --check --status); then
        rm -f "$TMP/$name"
        die "$name não tem o SHA-256 esperado e foi apagado"
    fi
    echo "OK    $name"
}

main() {
    local prefix part tools=()
    case "${1:-}" in
    "" | -*)
        sed -n '4,/^set /{/^set /d;s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}"
        exit 2
        ;;
    esac
    [ "$(uname -sm)" = "Linux x86_64" ] || die "os pacotes são de Linux x86-64"
    DIR=$(realpath -m "$1")
    [[ $DIR =~ ^[A-Za-z0-9_./+-]+$ ]] || die "o caminho $DIR tem espaço ou símbolo que o build não aceita"
    if [ -e "$DIR" ] && [ ! -e "$DIR/.r8q-compiladores" ] && [ -n "$(ls -A "$DIR")" ]; then
        die "$DIR tem outros arquivos, use uma pasta nova"
    fi
    if [ -f "$DIR/pronto" ]; then
        echo "OK    já instalado em $DIR"
        exit 0
    fi
    TMP=$DIR/baixados
    mkdir -p "$TMP"
    touch "$DIR/.r8q-compiladores"

    fetch "$LLVM_URL" "LLVM-$LLVM-Linux-X64.tar.xz"
    for part in "rustc-$RUST-$HOST" "rust-std-$RUST-$HOST" "cargo-$RUST-$HOST" "rust-src-$RUST"; do fetch "$RUST_URL" "$part.tar.xz"; done

    # O pacote inteiro ocupa mais de 10 GB. O kernel usa só isto.
    prefix=LLVM-$LLVM-Linux-X64
    for part in clang "clang-${LLVM%%.*}" clang++ ld.lld lld llvm-ar llvm-ranlib llvm-nm llvm-objcopy llvm-strip llvm-objdump llvm-readelf \
        llvm-readobj llvm-symbolizer llvm-size llvm-dwarfdump llvm-modextract llvm-link llvm-profdata llvm-profgen; do tools+=("$prefix/bin/$part"); done
    echo "      abrindo o LLVM"
    tar -xJf "$TMP/$prefix.tar.xz" -C "$DIR" --strip-components=1 --no-same-owner --wildcards "${tools[@]}" "$prefix/lib/libclang.so*" "$prefix/lib/clang/*"
    for part in "rustc-$RUST-$HOST" "rust-std-$RUST-$HOST" "cargo-$RUST-$HOST" "rust-src-$RUST"; do
        tar -xJf "$TMP/$part.tar.xz" -C "$TMP" --no-same-owner
        bash "$TMP/$part/install.sh" --prefix="$DIR" --disable-ldconfig --without=rust-docs >/dev/null
        rm -rf "${TMP:?}/$part"
    done
    echo "      compilando o bindgen $BINDGEN"
    PATH=$DIR/bin:$PATH LIBCLANG_PATH=$DIR/lib CARGO_HOME=$TMP/cargo RUSTC=$DIR/bin/rustc CARGO_TARGET_DIR=$TMP/alvo \
        cargo install --quiet --locked --root "$DIR" bindgen-cli --version "$BINDGEN" || die "o bindgen não compilou"

    "$DIR/bin/clang" --version | sed -n 1p
    "$DIR/bin/rustc" --version
    "$DIR/bin/bindgen" --version
    rm -rf "$TMP"
    touch "$DIR/pronto"
    echo "OK    use R8Q_LLVM=$DIR"
}

main "$@"
