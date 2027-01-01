#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# shellcheck disable=SC2317,SC2329  # as etapas são chamadas pelo nome
#
# Sincroniza, aplica a série, compila e confere a ROM do r8q.
#
#   tools/build_rom.sh <workspace> [etapa...]
#
# Etapas, sempre nesta ordem: host init sync patch product images rom check report
# Sem etapas, roda todas. A primeira falha para tudo e deixa o erro na tela.
#
# Variáveis:
#   R8Q_SOURCE       lock (padrão) usa o manifesto congelado, branch usa a ponta de 17.0
#   R8Q_VARIANT      userdebug (padrão), user ou lab
#   R8Q_PROFILE      perfil de patches/series.json (padrão reference, que é só a base)
#   R8Q_GROUPS       grupos opcionais além dos do perfil, separados por espaço
#   R8Q_JOBS         downloads ao mesmo tempo no repo sync (padrão 4)
#   R8Q_BUILD_JOBS   tarefas ao mesmo tempo na compilação (padrão: o Android decide)
#   R8Q_CCACHE       diretório do ccache, desligado por padrão
#   R8Q_REPORT       onde gravar o relatório (padrão <workspace>/relatorios/<build>-<variante>-<perfil>)
#   R8Q_MIN_RAM_GB   mínimo de RAM (padrão 64)
#   R8Q_MIN_DISK_GB  mínimo de disco livre para começar (padrão 400)
#
# A saída fica em out, e out/.r8q diz de que conjunto ela é: <variante>-<perfil>-<id>. Ao trocar de
# conjunto, ela é guardada em out-<conjunto>, e a do novo volta para out. O id muda com os grupos, os
# patches e o manifesto, que fixa também os compiladores. Nada é publicado, assinado com chave
# própria nem instalado em aparelho, e nenhum arquivo local é sobrescrito.
set -euo pipefail

STAGES=(host init sync patch product images rom check report)
KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
URL=https://github.com/crdroidandroid/android.git
BRANCH=17.0

die() {
    printf 'ERRO  %s\n' "$*" >&2
    exit 1
}

tool() {
    python3 -B "$KIT/tools/$1" "${@:2}"
}

# Copia só se o destino não existir. Um arquivo igual serve, um diferente é de alguém.
install_new() {
    if [ -e "$2" ]; then
        cmp -s "$1" "$2" || die "$2 já existe e é diferente, confira antes de trocar"
    else
        cp "$1" "$2"
    fi
}

stage_host() {
    local need missing=() ram disk dir
    [ "$(uname -sm)" = "Linux x86_64" ] || die "o build precisa de Linux x86-64, aqui é $(uname -sm)"
    for need in repo git git-lfs python3 curl zip unzip m4 make cc flex bison; do
        command -v "$need" >/dev/null || missing+=("$need")
    done
    [ ${#missing[@]} -eq 0 ] || die "faltam programas: ${missing[*]}"
    ram=$(awk '/^MemTotal/ {print int($2 / 1000000)}' /proc/meminfo)
    [ "$ram" -ge "${R8Q_MIN_RAM_GB:-64}" ] || die "há $ram GB de RAM, o mínimo é ${R8Q_MIN_RAM_GB:-64}"

    dir=$(dirname "$WS")
    while :; do
        if [ -e "$dir/.repo" ] || [ -e "$dir/.git" ]; then
            die "$WS fica dentro de outro checkout, em $dir"
        fi
        [ "$dir" != / ] || break
        dir=$(dirname "$dir")
    done
    mkdir -p "$WS"
    if [ ! -d "$WS/.repo" ] && [ -n "$(ls -A "$WS")" ]; then
        die "$WS tem outros arquivos, use um diretório só para o Android"
    fi
    disk=$(df -Pk "$WS" | awk 'NR == 2 {print int($4 / 1000000)}')
    if [ ! -d "$WS/.repo" ] && [ "$disk" -lt "${R8Q_MIN_DISK_GB:-400}" ]; then
        die "há $disk GB livres em $WS, o mínimo é ${R8Q_MIN_DISK_GB:-400}"
    fi
    dir=$(mktemp -d "$WS/.r8q-XXXXXX")
    touch "$dir/a"
    if [ -e "$dir/A" ]; then
        rm -r "$dir"
        die "o disco de $WS não separa maiúsculas de minúsculas"
    fi
    rm -r "$dir"
    echo "OK    $ram GB de RAM, $disk GB livres"
}

# A pasta tem que se chamar out: o kernel.mk só completa o caminho com esse nome, e o siso recusa um
# caminho completo. Por isso os conjuntos se revezam nela em vez de cada um ter a sua.
open_out() {
    local now=
    cd "$WS"
    if [ -e out ] || [ -L out ]; then
        now=$(cat out/.r8q 2>/dev/null) || die "$WS/out não foi criada por este script. Mova ou apague antes"
        [ "$now" != "$1" ] || return 0
        [ ! -e "out-$now" ] || die "out é do conjunto $now, mas out-$now também existe"
    fi
    [ ! -e "out-$1" ] || [ "$(cat "out-$1/.r8q" 2>/dev/null)" = "$1" ] || die "$WS/out-$1 é de uma versão antiga deste script. Apague"
    if [ -n "$now" ]; then
        mv out "out-$now"
        echo "OK    a saída de $now ficou guardada em out-$now"
    fi
    if [ -e "out-$1" ]; then
        mv "out-$1" out
    else
        mkdir out
        echo "$1" >out/.r8q
    fi
}

stage_init() {
    local head want
    cd "$WS"
    [ -d .repo ] || repo init -u "$URL" -b "$BRANCH" --git-lfs --no-clone-bundle
    want=$(json rom manifest revision)
    if [ "$SOURCE" = lock ]; then
        [ ! -e .repo/local_manifests/r8q-mainline.xml ] ||
            die "o lock já traz os projetos do r8q. Tire .repo/local_manifests/r8q-mainline.xml ou use R8Q_SOURCE=branch"
        install_new "$LOCK" ".repo/manifests/${LOCK##*/}"
        # O lock vira o manifesto do checkout. Com "repo sync -m", um "repo sync"
        # sem argumentos apagaria depois os projetos que só o lock tem.
        repo init -m "${LOCK##*/}"
    else
        repo init -m default.xml
        head=$(git -C .repo/manifests rev-parse HEAD)
        [ "$head" = "$want" ] || echo "AVISO o crDroid está em $head e o recorte foi feito em $want"
        repo manifest --no-local-manifests -o base.xml
        tool check_sources.py --base base.xml
        mkdir -p .repo/local_manifests
        install_new "$KIT/manifests/r8q-mainline.xml" .repo/local_manifests/r8q-mainline.xml
    fi
    repo manifest -o planned.xml
    tool check_sources.py --planned planned.xml
}

stage_sync() {
    local path paths present=()
    cd "$WS"
    # Os projetos voltam à base antes, para o repo não encontrar commits locais.
    paths=$(python3 -c 'import json, sys
print(*[p["path"] for p in json.load(open(sys.argv[1], encoding="utf-8"))["projects"]])' "$KIT/patches/series.json")
    for path in $paths; do
        [ ! -e "$path/.git" ] || present+=(--project "$path")
    done
    [ ${#present[@]} -eq 0 ] || tool patches.py revert --workspace "$WS" "${present[@]}"
    repo sync -c -j"${R8Q_JOBS:-4}" --no-tags --no-clone-bundle --fail-fast
    repo manifest -r -o upstream.lock.xml
    tool check_sources.py --effective upstream.lock.xml
}

stage_patch() {
    tool patches.py apply --workspace "$WS" --switch "${CHOICE[@]}"
    tool patches.py status --workspace "$WS"
}

# Roda uma função no ambiente do Android, que não aceita set -eu.
android() (
    set +eu
    cd "$WS" || exit 1
    # Se o produto não resolver, o crDroid procura a árvore no GitHub e roda repo sync
    # --force-sync nela, o que desfaria a série sem avisar. Assim ele só diz o que faria.
    export ROOMSERVICE_DRYRUN=true
    # shellcheck source=/dev/null
    source build/envsetup.sh
    breakfast r8q "$BUILD" || exit 1
    "$@"
)

check_vars() {
    local name want got bad=0
    while IFS='=' read -r name want; do
        got=$(get_build_var "$name")
        if [ "$got" = "$want" ]; then
            echo "OK    $name=$got"
        else
            echo "FALHA $name=$got, esperado $want"
            bad=1
        fi
    done < <(json expect; echo "TARGET_BUILD_VARIANT=$BUILD")
    echo "      BOARD_KERNEL_CMDLINE=$(get_build_var BOARD_KERNEL_CMDLINE)"
    return $bad
}

# A build só compila a política no meio do caminho. Aqui leva segundos, com as
# pastas e as flags que o produto resolveu.
policy() {
    local vars bad=0
    vars=$(mktemp)
    build/soong/soong_ui.bash --dumpvars-mode --vars="BOARD_VENDOR_SEPOLICY_DIRS SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS \
        SYSTEM_EXT_PUBLIC_SEPOLICY_DIRS TARGET_RESTRICTS_ASHMEM_USAGE \
        $(grep -o 'RELEASE_[A-Z0-9_]*' system/sepolicy/flagging/Android.bp | sort -u | tr '\n' ' ')" >"$vars" &&
        tool check_sepolicy.py --workspace "$WS" --vars "$vars" || bad=1
    rm -f "$vars"
    return $bad
}

product() { check_vars && policy && m "${LIMIT[@]}" nothing; }
images() { m "${LIMIT[@]}" kernel dtboimage && m "${LIMIT[@]}" bootimage recoveryimage; }
rom() { mka "${LIMIT[@]}" bacon; }

stage_product() { android product; }
stage_images() { android images; }
stage_rom() { android rom; }

# A soma continua depois de uma falha para o relatório sair completo.
checks() {
    local bad=0 kernel=$OUT/obj/KERNEL_OBJ modules lists zip group variant=() groups=()
    for group in $ACTIVE; do groups+=(--group "$group"); done
    lists=$(mktemp)
    get_build_var BOARD_VENDOR_KERNEL_MODULES_LOAD >"$lists"
    modules=$OUT/obj/PACKAGING/kernel_modules_intermediates/lib/modules/$(cat "$kernel/include/config/kernel.release")
    zip=$(find "$OUT" -maxdepth 1 -name 'crDroidAndroid-*-r8q-*.zip' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)
    [ "$VARIANT" != lab ] || variant=(--variant lab)
    tool kernel_config.py check --config "$kernel/.config" "${variant[@]}" "${groups[@]}" || bad=1
    tool check_modules.py --modules "$modules" --installed "$OUT/vendor_dlkm/lib/modules" --image "$kernel/arch/arm64/boot/Image" --load "$lists" \
        --dtb "$kernel/arch/arm64/boot/dts/qcom/sm8250-samsung-r8q.dtb" --options device/samsung/r8q/configs/modprobe/modules.options || bad=1
    [ "$VARIANT" != lab ] || variant=(--lab)
    tool check_boot.py --boot "$OUT/boot.img" --recovery "$OUT/recovery.img" --dtbo "$OUT/dtbo.img" --load "$lists" "${variant[@]}" || bad=1
    tool check_super.py --dir "$OUT" || bad=1
    tool check_hals.py --out "$OUT" "${groups[@]}" || bad=1
    if [ -n "$zip" ]; then
        tool check_ota.py "$zip" || bad=1
    else
        echo "FALHA não há ZIP da ROM em $OUT"
        bad=1
    fi
    rm -f "$lists"
    return $bad
}

stage_check() {
    mkdir -p "$REPORT/publico"
    android checks | tee "$REPORT/publico/imagens.txt"
}

# publico/ pode sair da máquina depois de lido. privado/ não sai, e o ZIP da ROM
# também não: leva firmware sem licença clara de redistribuição.
report() {
    set -e
    local kernel=$OUT/obj/KERNEL_OBJ public=$REPORT/publico private=$REPORT/privado file
    mkdir -p "$public/licencas" "$private"
    cp "$WS/upstream.lock.xml" "$public/manifesto.xml"
    cp "$kernel/.config" "$public/kernel.config"
    cp "$KIT/patches/series.json" "$public/series.json"
    (cd "$KIT/patches" && find . -name '*.patch' -print0 | sort -z | xargs -0 sha256sum) >"$public/patches.sha256"
    tool patches.py status --workspace "$WS" >"$public/patches.txt"
    (cd "$OUT" && find . -maxdepth 1 \( -name '*.img' -o -name 'crDroidAndroid-*.zip' \) -print0 | sort -z | xargs -0 sha256sum) >"$public/imagens.sha256"
    {
        echo "repositório: $(git -C "$KIT" rev-parse HEAD)$DIRTY"
        echo "variante: $VARIANT, perfil: $LABEL, grupos: base $ACTIVE"
        echo "identidade do conjunto: $SET"
        echo "origem: $SOURCE, manifesto do crDroid $(git -C .repo/manifests rev-parse HEAD)"
        grep -E '^CONFIG_(CC|RUSTC|LD)_VERSION_TEXT|^CONFIG_(RUSTC_LLVM|LLD|PAHOLE|BINDGEN)_VERSION|^CONFIG_LOCALVERSION=' "$kernel/.config"
        grep -ao 'Linux version [^ ]*' "$kernel/arch/arm64/boot/Image" | head -n 1
        echo "código do kernel: $(json kernel url) em $(json kernel revision), com patches/kernel/mainline/sm8250 deste repositório"
    } >"$public/versoes.txt"
    find "$OUT" -path '*/etc/NOTICE.xml.gz' -not -path '*/obj/*' | while read -r file; do
        cp "$file" "$public/licencas/$(basename "$(dirname "$(dirname "$file")")").xml.gz"
    done
    file=$OUT_DIR/error.log
    [ ! -f "$file" ] || tool redact.py <"$file" | sed "s|$WS|WS|g; s|$HOME|HOME|g" >"$public/erros.txt"
    cp "$kernel/vmlinux" "$kernel/System.map" "$private/"
    echo "símbolos do Android: $OUT/symbols" >"$private/LEIA.txt"
    echo "OK    relatório em $REPORT"
}

stage_report() { android report; }

json() {
    python3 -c 'import json, sys
node = json.load(open(sys.argv[1], encoding="utf-8"))
for key in sys.argv[2:]: node = node[key]
print("\n".join(f"{k}={v}" for k, v in node.items()) if isinstance(node, dict) else node)' "$KIT/research/r8q-sources.json" "$@"
}

main() {
    local chosen=() started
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
    [ ${#chosen[@]} -gt 0 ] || chosen=("${STAGES[@]}")

    SOURCE=${R8Q_SOURCE:-lock}
    VARIANT=${R8Q_VARIANT:-userdebug}
    case $SOURCE in
    lock)
        LOCK=$(find "$KIT/manifests/lock" -name '*.xml' | sort | tail -n 1)
        [ -n "$LOCK" ] || die "não há manifesto em manifests/lock"
        ;;
    branch) ;;
    *) die "R8Q_SOURCE é lock ou branch" ;;
    esac
    BUILD=$VARIANT
    case $VARIANT in
    user | userdebug) unset R8Q_LAB_BUILD WITH_ADB_INSECURE ;;
    lab)
        BUILD=userdebug
        # Sem isto o crDroid põe ro.debuggable=0 também na userdebug, e nem o recovery dá root ao adb
        export R8Q_LAB_BUILD=true WITH_ADB_INSECURE=true
        ;;
    *) die "R8Q_VARIANT é userdebug, user ou lab" ;;
    esac

    LABEL=${R8Q_PROFILE:-reference}
    CHOICE=(--profile "$LABEL")
    [ -z "${R8Q_GROUPS:-}" ] || LABEL=avulso
    for stage in ${R8Q_GROUPS:-}; do CHOICE+=(--group "$stage"); done
    ACTIVE=$(tool patches.py groups "${CHOICE[@]}") || die "$ACTIVE"
    SET=$(tool patches.py id "${CHOICE[@]}" --extra "${LOCK:-$KIT/manifests/r8q-mainline.xml}")
    LIMIT=()
    [ -z "${R8Q_BUILD_JOBS:-}" ] || LIMIT=(-j"$R8Q_BUILD_JOBS")
    [[ ${R8Q_BUILD_JOBS:-1} =~ ^[1-9][0-9]*$ ]] || die "R8Q_BUILD_JOBS é um número"

    # A versão da ROM aponta para o commit deste repositório, sem nome de usuário nem de máquina.
    DIRTY=
    [ -z "$(git -C "$KIT" status --porcelain)" ] || DIRTY=-modificado
    BUILD_NUMBER=r8q.$(git -C "$KIT" rev-parse --short=12 HEAD).$SET$DIRTY
    BUILD_DATETIME=$(git -C "$KIT" log -1 --format=%ct)
    export BUILD_NUMBER BUILD_DATETIME BUILD_USERNAME=r8q BUILD_HOSTNAME=r8q
    export OUT_DIR=out
    REPORT=${R8Q_REPORT:-$WS/relatorios/$BUILD_NUMBER-$VARIANT-$LABEL}
    if [ -n "${R8Q_CCACHE:-}" ]; then
        # Um cache por conjunto de fontes: o manifesto fixa também os compiladores.
        CCACHE_DIR=$R8Q_CCACHE/$(sha256sum "${LOCK:-$KIT/manifests/r8q-mainline.xml}" | cut -c1-12)-$VARIANT
        CCACHE_EXEC=$(command -v ccache) || die "R8Q_CCACHE pede o ccache instalado"
        export USE_CCACHE=1 CCACHE_DIR CCACHE_EXEC
    fi

    # Sem "||" na chamada: ele desligaria o set -e dentro da etapa.
    trap '[ $? -eq 0 ] || echo "ERRO  a etapa $stage falhou" >&2' EXIT
    for stage in "${STAGES[@]}"; do
        [[ " ${chosen[*]} " == *" $stage "* ]] || continue
        printf '\n== %s\n' "$stage"
        started=$SECONDS
        case $stage in product | images | rom | check | report) open_out "$VARIANT-$LABEL-$SET" ;; esac
        "stage_$stage"
        echo "== $stage pronta em $((SECONDS - started)) s"
    done
    trap - EXIT
}

main "$@"
