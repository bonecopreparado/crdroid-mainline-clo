#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# shellcheck disable=SC2317,SC2329  # as etapas são chamadas pelo nome
#
# Compila e testa só o kernel do r8q, sem sincronizar o Android.
#
#   tools/build_kernel.sh <workspace> [etapa...]
#
# Etapas, sempre nesta ordem: fetch prebuilts patch config build test report vm debug cfi
# Sem etapas: fetch patch config build test report.
#
#   fetch      baixa quatro projetos do manifesto congelado: kernel, aparelho e as duas pastas de
#              fragmentos. Em um checkout completo, pula
#   prebuilts  baixa só as versões de Clang, Rust e bindgen que a ROM usa. Pede android.googlesource.com
#   patch      aplica a série do perfil no kernel e no aparelho
#   config     gera a .config como o build da ROM e confere a política
#   build      Image, módulos e o DTB do r8q
#   test       testes de host que leem o kernel aplicado
#   report     tamanhos, versões, folga de boot e a diferença para a referência
#   vm         outra saída, com tests/vm/vm.config, e os testes no QEMU: boot, CPU e memória
#   debug      o mesmo com KASAN, lockdep e kmemleak
#   cfi        outra saída, só para achar função chamada por ponteiro de outro tipo
#
# Variáveis:
#   R8Q_PROFILE      perfil de patches/series.json (padrão reference)
#   R8Q_GROUPS       grupos além dos do perfil, separados por espaço
#   R8Q_BUILD_JOBS   tarefas do make (padrão: todos os núcleos)
#   R8Q_LLVM         pasta com bin/clang, por exemplo a do tools/get_toolchain.sh. "system" usa o
#                    PATH. Sem ela, usa os prebuilts do workspace e, se não houver, o PATH
#   R8Q_EXTRA_CONFIG outro fragmento, aplicado depois dos do aparelho
#   R8Q_CCACHE       pasta do ccache. Sem ela, compila tudo de novo
#
# Cada conjunto sai em <workspace>/out-kernel/<perfil>-<id>, com -vm, -debug e -cfi à parte. O id
# muda com os grupos, os patches, as revisões e os compiladores. Este kernel não serve para instalar
# sozinho: os módulos, o DTB e a boot.img têm que sair da mesma build, que é a da ROM.
set -euo pipefail

STAGES=(fetch prebuilts patch config build test report vm debug cfi)
DEFAULT=(fetch patch config build test report)
KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
KERNEL_PATH=kernel/mainline/sm8250
DEVICE_PATH=device/samsung/r8q
PROJECTS=("$KERNEL_PATH" "$DEVICE_PATH" kernel/mainline/configs kernel/configs)
DTB=qcom/sm8250-samsung-r8q.dtb

die() {
    printf 'ERRO  %s\n' "$*" >&2
    exit 1
}

tool() {
    python3 -B "$KIT/tools/$1" "${@:2}"
}

# Imprime "caminho endereço revisão" dos projetos pedidos, como estão no manifesto congelado.
locked() {
    python3 -B - "$KIT/tools" "$LOCK" "$@" <<'PY'
import sys
import urllib.parse
import xml.etree.ElementTree as ElementTree

root = ElementTree.parse(sys.argv[2]).getroot()
remotes, default = {r.get("name"): r for r in root.findall("remote")}, root.find("default")
projects = {p.get("path") or p.get("name"): p for p in root.findall("project")}
for path in sys.argv[3:]:
    if path not in projects:
        sys.exit(f"ERRO  {path} não está no manifesto congelado")
    p = projects[path]
    remote = remotes[p.get("remote") or default.get("remote")]
    base = urllib.parse.urljoin("https://github.com/crdroidandroid/android", remote.get("fetch") + "/")
    print(path, base.rstrip("/") + "/" + p.get("name"), p.get("revision") or remote.get("revision"))
PY
}

# Baixa uma revisão exata, sem histórico. Com pastas no fim, só elas.
fetch_one() {
    local path=$1 url=$2 revision=$3 have
    shift 3
    if [ -d "$WS/$path/.git" ]; then
        if git -C "$WS/$path" merge-base --is-ancestor "$revision^{commit}" HEAD 2>/dev/null; then
            # Um workspace de uma versão antiga deste script pode não ter todas as pastas
            for have in "$@"; do
                [ -e "$WS/$path/$have" ] || GIT_TERMINAL_PROMPT=0 git -C "$WS/$path" sparse-checkout add "$have" || die "não baixei $have de $path"
            done
            echo "OK    $path já está em $(git -C "$WS/$path" rev-parse --short=12 HEAD)"
            return
        fi
        have=$(git -C "$WS/$path" rev-parse --short=12 HEAD 2>/dev/null) || have=vazio
        [ "$have" = vazio ] || die "$path está em $have, e o manifesto pede ${revision:0:12}. Use um workspace novo"
    fi
    mkdir -p "$WS/$path"
    git -C "$WS/$path" init -q
    [ $# -eq 0 ] || git -C "$WS/$path" sparse-checkout set --cone "$@"
    echo "      $path de $url"
    GIT_TERMINAL_PROMPT=0 git -C "$WS/$path" -c gc.auto=0 fetch --depth 1 --no-tags ${1:+--filter=blob:none} "$url" "$revision" ||
        die "não baixei $path. Rode tools/doctor.sh $WS para saber se é rede, permissão ou commit que sumiu"
    GIT_TERMINAL_PROMPT=0 git -C "$WS/$path" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
    echo "OK    $path em $(git -C "$WS/$path" rev-parse --short=12 HEAD)"
}

stage_fetch() {
    local rows path url revision
    if [ -d "$WS/.repo" ]; then
        echo "OK    $WS é um checkout completo, uso o que está nele"
        return
    fi
    mkdir -p "$WS"
    if [ ! -e "$WS/.r8q-so-kernel" ] && [ -n "$(ls -A "$WS")" ]; then
        die "$WS tem outros arquivos, use um diretório novo"
    fi
    echo "Só o kernel e as configurações do r8q. Não é um checkout do Android: a ROM pede outro diretório." >"$WS/.r8q-so-kernel"
    rows=$(locked "${PROJECTS[@]}")
    while read -r path url revision; do fetch_one "$path" "$url" "$revision"; done <<<"$rows"
}

# O Clang da ROM. O crDroid troca o padrão do Soong, e o envsetup.sh dele lê a versão com este mesmo programa.
rom_clang() {
    local script=$WS/vendor/lineage/tools/get_clang_version.py version=
    [ ! -f "$script" ] || version=$(cd "$WS" && python3 -B "$script")
    [ -n "$version" ] || version=$(sed -n 's/.*ClangDefaultVersion *= *"\(.*\)".*/\1/p' "$WS/build/soong/cc/config/global.go" 2>/dev/null) || true
    echo "$version"
}

# As versões saem do código do Soong e do crDroid no manifesto, não daqui.
stage_prebuilts() {
    local clang rust bindgen path url revision
    [ ! -d "$WS/.repo" ] || return 0
    read -r path url revision < <(locked vendor/lineage)
    fetch_one "$path" "$url" "$revision" build/tools tools vars release/flag_values
    read -r path url revision < <(locked build/soong)
    fetch_one "$path" "$url" "$revision" cc/config rust
    clang=$(rom_clang)
    rust=$(sed -n 's/.*RustDefaultVersion *= *"\(.*\)".*/\1/p' "$WS/$path/rust/config/global.go")
    bindgen=$(sed -n 's/.*bindgenClangVersion *= *"\(.*\)".*/\1/p' "$WS/$path/rust/bindgen.go")
    [ -n "$clang" ] && [ -n "$rust" ] && [ -n "$bindgen" ] || die "não achei as versões em $path"
    echo "      a ROM usa $clang e Rust $rust, com o libclang de $bindgen se o dela não servir ao bindgen"
    read -r path url revision < <(locked prebuilts/clang/host/linux-x86)
    fetch_one "$path" "$url" "$revision" "$clang" "$bindgen"
    read -r path url revision < <(locked prebuilts/rust-toolchain/linux-x86)
    fetch_one "$path" "$url" "$revision" "$rust"
    read -r path url revision < <(locked prebuilts/clang-tools)
    fetch_one "$path" "$url" "$revision" linux-x86
}

# Os compiladores, na ordem que a ajuda diz. O mesmo PATH do BoardConfigKernel.mk do crDroid.
toolchain() {
    local clang rust select host=$WS/prebuilts
    if [ -n "${R8Q_LLVM:-}" ]; then
        if [ "$R8Q_LLVM" != system ]; then
            [ -x "$R8Q_LLVM/bin/clang" ] || die "não há bin/clang em R8Q_LLVM=$R8Q_LLVM"
            PATH=$R8Q_LLVM/bin:$PATH
            export LIBCLANG_PATH=$R8Q_LLVM/lib
        fi
    else
        clang=$host/clang/host/linux-x86/$(rom_clang)/bin/clang
        # Sem a pasta, o find sai com erro, e isso não é uma falha.
        [ -x "$clang" ] || clang=$({ find "$host/clang/host/linux-x86" -maxdepth 3 -path '*/clang-r*/bin/clang' 2>/dev/null || true; } | sort | tail -n 1)
        rust=$({ find "$host/rust-toolchain/linux-x86" -maxdepth 3 -path '*/bin/rustc' 2>/dev/null || true; } | sort | tail -n 1)
        if [ -n "$clang" ]; then
            PATH=$(dirname "$clang")${rust:+:$(dirname "$rust")}:$host/clang-tools/linux-x86/bin:$PATH
            export LIBCLANG_PATH=${clang%/bin/clang}/lib
            # O libclang 22.0.2 perde campos de struct no bindgen. O crDroid testa e escolhe outro.
            select=$WS/vendor/lineage/build/tools/select_kernel_libclang.sh
            [ ! -f "$select" ] || LIBCLANG_PATH=$(bash "$select" "$host/clang-tools/linux-x86/bin/bindgen" "${clang%/bin/clang}" "$host/clang/host/linux-x86")
        fi
    fi
    export PATH
    for tool in clang ld.lld llvm-nm rustc bindgen; do
        command -v "$tool" >/dev/null || die "falta $tool. Rode tools/doctor.sh, ou a etapa prebuilts"
    done
}

versions() {
    clang --version | sed -n 1p
    ld.lld --version | sed -n 1p
    rustc --version
    bindgen --version
}

jobs() { echo "${R8Q_BUILD_JOBS:-$(nproc)}"; }

kmake() {
    local out=$1
    shift
    if [ -n "${R8Q_CCACHE:-}" ]; then
        export CCACHE_DIR=$R8Q_CCACHE
        set -- CC="ccache clang" "$@"
    fi
    # Os mesmos nomes e a mesma data que o build da ROM grava no kernel.
    make -C "$KERNEL" O="$out" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j"$(jobs)" \
        KBUILD_BUILD_USER=build-user KBUILD_BUILD_HOST=build-host \
        KBUILD_BUILD_TIMESTAMP="$(TZ=UTC git -C "$KERNEL" log -1 --date=format-local:'%a %b %d %H:%M:%S UTC %Y' --format=%cd)" "$@"
}

compile() {
    local out=$1 started=$SECONDS warnings
    shift
    if ! kmake "$out" "$@" >"$out/build.log" 2>&1; then
        grep -m 5 -E 'error:|Error [0-9]|No such file' "$out/build.log" >&2 || tail -n 15 "$out/build.log" >&2
        die "a compilação falhou, o log inteiro está em $out/build.log"
    fi
    warnings=$(grep -c 'warning:' "$out/build.log") || true
    echo "OK    $* em $((SECONDS - started)) s, $warnings aviso(s)"
}

generate() {
    local out=$1 fragment extra=()
    shift
    mkdir -p "$out"
    for fragment in ${R8Q_EXTRA_CONFIG:-} "$@"; do extra+=(--extra "$fragment"); done
    tool kernel_config.py generate --workspace "$WS" --out "$out" --jobs "$(jobs)" "${extra[@]}"
}

stage_patch() {
    tool patches.py apply --workspace "$WS" --project "$KERNEL_PATH" --project "$DEVICE_PATH" --switch "${CHOICE[@]}"
    tool patches.py status --workspace "$WS" --project "$KERNEL_PATH" --project "$DEVICE_PATH"
}

stage_config() {
    local group rules=()
    generate "$KOUT"
    cp "$IDENTITY" "$KOUT/identidade.txt"
    kmake "$KOUT" -s rustavailable || die "o kernel recusou este Rust ou este bindgen"
    for group in $ACTIVE; do rules+=(--group "$group"); done
    tool kernel_config.py check --config "$KOUT/.config" "${rules[@]}"
}

stage_build() {
    [ -f "$KOUT/.config" ] || die "rode a etapa config antes"
    compile "$KOUT" Image modules "$DTB"
}

stage_test() {
    bash "$KIT/tests/gpu_governor/run.sh" "$KERNEL"
    [ ! -f "$KOUT/arch/arm64/boot/dts/$DTB" ] || tool gpu_opp.py inventory --source "$KERNEL" --dtb "$KOUT/arch/arm64/boot/dts/$DTB"
}

stage_report() {
    local base=() other
    other=$(find "$WS/out-kernel" -maxdepth 1 -name 'reference-*' ! -name '*-vm' ! -name '*-debug' ! -name '*-cfi' -printf '%T@ %p\n' |
        sort -n | tail -n 1 | cut -d' ' -f2-)
    if [ -n "$other" ] && [ "$other" != "$KOUT" ] && [ -f "$other/arch/arm64/boot/Image" ]; then
        base=(--base "$other")
        echo "      comparando com ${other##*/}"
    fi
    cat "$KOUT/identidade.txt"
    tool kernel_report.py "$KOUT" "${base[@]}" --json "$KOUT/relatorio.json" | tee "$KOUT/relatorio.txt"
}

# Uma saída à parte: a configuração da VM não pode se misturar com a do aparelho.
machine() {
    local out=$1
    shift
    generate "$out" "$KIT/tests/vm/vm.config" "$@"
    # O DTB não depende da configuração, e o teste da CPU tira dele as tabelas do r8q.
    compile "$out" Image modules "$DTB"
    # Os testes compilam módulos próprios e precisam do mesmo Clang.
    python3 -B "$KIT/tests/vm/run_vm.py" --kernel-out "$out" --cmdline "$(<"$KIT/research/cmdline.txt")" --log "$out/vm.log" --json "$out/vm.json"
}

stage_vm() {
    machine "$KOUT-vm"
    python3 -B "$KIT/tests/vm/run_cpu.py" --kernel-out "$KOUT-vm" --log "$KOUT-vm/cpu.log" --json "$KOUT-vm/cpu.json"
    python3 -B "$KIT/tests/vm/run_mem.py" --kernel-out "$KOUT-vm" --log "$KOUT-vm/mem.log" --json "$KOUT-vm/mem.json"
}

stage_debug() {
    machine "$KOUT-debug" "$KIT/tests/vm/debug.config"
    # O KASAN multiplica o trabalho e a memória. Aqui só interessa se ele acha defeito.
    python3 -B "$KIT/tests/vm/run_mem.py" --kernel-out "$KOUT-debug" --part integridade --visits 12000 --memory 768 \
        --log "$KOUT-debug/mem.log" --json "$KOUT-debug/mem.json"
}

stage_cfi() {
    local found
    [ -f "$KOUT/.config" ] || die "rode a etapa config antes"
    mkdir -p "$KOUT-cfi"
    cp "$KOUT/.config" "$KOUT-cfi/.config"
    compile "$KOUT-cfi" KCFLAGS=-Wincompatible-function-pointer-types-strict Image modules
    found=$(grep -c 'Wincompatible-function-pointer-types-strict' "$KOUT-cfi/build.log") || true
    [ "$found" -eq 0 ] || die "$found lugar(es) guardam uma função com o tipo errado, e o CFI derruba o kernel ali. Veja $KOUT-cfi/build.log"
}

main() {
    local chosen=() started path
    case "${1:-}" in
    "" | -h | --help)
        sed -n '5,/^set /{/^set /d;s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}"
        exit 2
        ;;
    esac
    WS=$(realpath -m "$1")
    shift
    [[ $WS =~ ^[A-Za-z0-9_./+-]+$ ]] || die "o caminho $WS tem espaço ou símbolo que o build não aceita"
    for stage in "$@"; do
        [[ " ${STAGES[*]} " == *" $stage "* ]] || die "etapa desconhecida: $stage"
        chosen+=("$stage")
    done
    [ ${#chosen[@]} -gt 0 ] || chosen=("${DEFAULT[@]}")
    [[ ${R8Q_BUILD_JOBS:-1} =~ ^[1-9][0-9]*$ ]] || die "R8Q_BUILD_JOBS é um número"
    LOCK=$(find "$KIT/manifests/lock" -name '*.xml' | sort | tail -n 1)
    [ -n "$LOCK" ] || die "não há manifesto em manifests/lock"
    KERNEL=$WS/$KERNEL_PATH

    # Grupos que não mexem no kernel não mudam nada aqui e ficam de fora da identidade.
    LABEL=${R8Q_PROFILE:-reference}
    CHOICE=(--profile "$LABEL")
    for stage in ${R8Q_GROUPS:-}; do CHOICE+=(--group "$stage"); done
    ACTIVE=$(tool patches.py groups "${CHOICE[@]}" --kernel) || die "$ACTIVE"
    [ -z "${R8Q_GROUPS:-}" ] || LABEL=avulso
    CHOICE=(--profile reference)
    for stage in $ACTIVE; do CHOICE+=(--group "$stage"); done

    trap '[ $? -eq 0 ] || echo "ERRO  a etapa $stage falhou" >&2' EXIT
    IDENTITY=$(mktemp)
    for stage in "${STAGES[@]}"; do
        [[ " ${chosen[*]} " == *" $stage "* ]] || continue
        printf '\n== %s\n' "$stage"
        started=$SECONDS
        # O compilador faz parte da identidade, então ele é escolhido antes da primeira etapa que o usa.
        if [[ " config build test report vm debug cfi " == *" $stage "* ]] && [ -z "${KOUT:-}" ]; then
            [ -d "$KERNEL" ] || die "não há kernel em $KERNEL, rode a etapa fetch"
            toolchain
            {
                echo "perfil: $LABEL, grupos do kernel: base $ACTIVE"
                for path in "${PROJECTS[@]}"; do locked "$path" | cut -d' ' -f1,3; done
                versions
                [ -z "${R8Q_EXTRA_CONFIG:-}" ] || sha256sum "$R8Q_EXTRA_CONFIG" | cut -c1-64
            } >"$IDENTITY"
            KOUT=$WS/out-kernel/$LABEL-$(tool patches.py id "${CHOICE[@]}" --extra "$IDENTITY")
            echo "      saída em $KOUT"
        fi
        "stage_$stage"
        echo "== $stage pronta em $((SECONDS - started)) s"
    done
    rm -f "$IDENTITY"
    trap - EXIT
}

main "$@"
