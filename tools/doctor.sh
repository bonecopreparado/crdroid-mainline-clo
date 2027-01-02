#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Diz o que falta nesta máquina para cada trilha. Só lê: não instala, não baixa e não muda nada.
#
#   tools/doctor.sh [workspace] [trilha...]
#
# Trilhas: kernel, vm, rom, aparelho e publicar. Sem trilha, confere kernel, vm e rom.
# O workspace é a pasta do Android ou a pasta mínima do tools/build_kernel.sh. Pode não existir ainda.
#
# R8Q_OFFLINE=1 pula as perguntas aos servidores.
#
# Na rede, três respostas pedem três providências, e o doctor separa: "sem resposta" é rede ou
# proxy, "sem acesso" é falta de credencial ou repositório que saiu do ar, "sumiu" é commit que o
# servidor não tem mais.
#
# Saída: 0 pronto, 1 falta alguma coisa, 3 só a rede falhou.
set -uo pipefail

KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TRACKS=(kernel vm rom aparelho publicar)
KERNEL_PROJECTS=(kernel/mainline/sm8250 device/samsung/r8q kernel/mainline/configs kernel/configs)
MISSING=0 NETWORK=0 PACKAGES=()

# trilha, o que procurar, pacote no Debian/Ubuntu, no Fedora e no Arch, e para quê. "h:" é um cabeçalho de C.
NEEDS='
kernel git git git git baixar as fontes
kernel python3 python3 python3 python ferramentas deste repositório
kernel make make make make Kbuild
kernel cc gcc gcc gcc bibliotecas do host
kernel flex flex flex flex Kconfig e dtc
kernel bison bison bison bison Kconfig e dtc
kernel bc bc bc bc constantes de tempo do kernel
kernel perl perl perl perl scripts do kernel
kernel cpio cpio cpio cpio cabeçalhos dentro do kernel
kernel h:gelf.h libelf-dev elfutils-libelf-devel libelf módulos
kernel h:elfutils/libdw.h libdw-dev elfutils-devel libelf versão dos símbolos (gendwarfksyms)
kernel h:zlib.h zlib1g-dev zlib-devel zlib versão dos símbolos (gendwarfksyms)
kernel h:openssl/evp.h libssl-dev openssl-devel openssl assinatura e certificados
kernel clang clang clang clang compilador, se não usar os prebuilts da ROM
kernel ld.lld lld lld lld ligador, idem
kernel llvm-nm llvm llvm llvm ferramentas de objeto, idem
vm qemu-system-aarch64 qemu-system-arm qemu-system-aarch64 qemu-system-aarch64 máquina virtual
vm aarch64-linux-gnu-gcc gcc-aarch64-linux-gnu gcc-aarch64-linux-gnu aarch64-linux-gnu-gcc programas de teste
vm dtc device-tree-compiler dtc dtc DTB da máquina virtual
vm fdtput device-tree-compiler dtc dtc DTB da máquina virtual
vm secilc secilc secilc secilc política SELinux dos testes
vm mkfs.erofs erofs-utils erofs-utils erofs-utils disco do teste de memória
rom repo repo repo repo baixar o Android
rom git-lfs git-lfs git-lfs git-lfs WebView e modelos
rom curl curl curl curl baixar o Android
rom zip zip zip zip pacotes
rom unzip unzip unzip unzip pacotes
rom m4 m4 m4 m4 build
rom make make make make build do kernel
rom cc gcc gcc gcc bibliotecas do host
rom flex flex flex flex build do kernel
rom bison bison bison bison build do kernel
rom bc bc bc bc build do kernel
rom perl perl perl perl build do kernel
rom cpio cpio cpio cpio build do kernel
rom h:zlib.h zlib1g-dev zlib-devel zlib build do kernel
rom h:gelf.h libelf-dev elfutils-libelf-devel libelf build do kernel
rom h:elfutils/libdw.h libdw-dev elfutils-devel libelf build do kernel
rom h:openssl/evp.h libssl-dev openssl-devel openssl build do kernel
rom ninja ninja-build ninja-build ninja driver da GPU (Mesa)
rom pkg-config pkg-config pkgconf pkgconf driver da GPU (Mesa)
rom mako-render python3-mako python3-mako python-mako driver da GPU (Mesa)
aparelho adb adb android-tools android-tools medições e logs
aparelho aarch64-linux-gnu-gcc gcc-aarch64-linux-gnu gcc-aarch64-linux-gnu aarch64-linux-gnu-gcc coletores nativos
publicar gh gh gh github-cli repositório e PR
'

say() { printf '%-6s %s\n' "$1" "$2"; }

lack() {
    say FALTA "$1"
    MISSING=1
}

wants() { [[ " ${CHOSEN[*]} " == *" $1 "* ]]; }

gigabytes() { awk -v k="$1" 'BEGIN {print int(k / 1000000)}'; }

machine() {
    local ram jobs dir free probe
    printf '\n== Máquina\n'
    say OK "$DISTRO, $(uname -sm), $(nproc) núcleos"
    [ "$(uname -sm)" = "Linux x86_64" ] || lack "Linux x86-64: os compiladores da ROM só existem para ele"
    ram=$(gigabytes "$(awk '/^MemTotal/ {print $2}' /proc/meminfo)")
    # Aqui, um clang do kernel chega a 0,6 GB, e o elo final sozinho a 3 GB.
    jobs=$((ram / 2))
    [ "$jobs" -ge 1 ] || jobs=1
    [ "$jobs" -le "$(nproc)" ] || jobs=$(nproc)
    if wants kernel || wants vm; then
        [ "$ram" -ge 7 ] || lack "RAM: há $ram GB, o kernel com informação de depuração pede 8"
        say OK "$ram GB de RAM. Para o kernel use R8Q_BUILD_JOBS=$jobs"
        # 55 minutos de CPU por build limpo, medidos em 4 vCPU de servidor. Só dá a ordem de grandeza.
        say OK "build limpo do kernel: perto de $((55 / jobs + 2)) minutos, se cada núcleo render como os do teste"
    fi
    if wants rom; then
        if [ "$ram" -ge "${R8Q_MIN_RAM_GB:-64}" ]; then
            say OK "$ram GB de RAM para a ROM. Se faltar no meio, use R8Q_BUILD_JOBS=$((ram / 4))"
        else
            lack "RAM para a ROM: há $ram GB, o Android 17 pede ${R8Q_MIN_RAM_GB:-64}"
        fi
    fi
    dir=${WS:-$PWD}
    while [ ! -d "$dir" ]; do dir=$(dirname "$dir"); done
    free=$(gigabytes "$(df -Pk "$dir" | awk 'NR == 2 {print $4}')")
    if wants kernel || wants vm; then
        # 2 GB de fontes, 3,5 GB por saída, 4 GB com KASAN, 4 GB de compiladores.
        [ "$free" -ge 10 ] || lack "disco em $dir: há $free GB, a trilha do kernel pede 10 e mais 3,5 por conjunto guardado"
        [ "$free" -lt 10 ] || say OK "$free GB livres em $dir. Cada conjunto de kernel guarda 3,5 GB, ou 11 com vm e debug"
    fi
    if wants rom && [ ! -d "${WS:-}/.repo" ]; then
        if [ "$free" -ge "${R8Q_MIN_DISK_GB:-400}" ]; then
            say OK "$free GB livres para a ROM. Cada out-<variante>-<perfil>-<id> a mais pede perto de 150"
        else
            lack "disco para a ROM em $dir: há $free GB, o primeiro checkout e build pedem ${R8Q_MIN_DISK_GB:-400}"
        fi
    fi
    # Escrever um arquivo seria a prova direta. Este script só lê, então pergunta ao que já existe.
    probe=$(find "$KIT" -maxdepth 1 -name README.md | head -n 1)
    [ -z "$probe" ] || [ ! -e "$KIT/readme.MD" ] || lack "o disco de $KIT não separa maiúsculas de minúsculas"
}

programs() {
    local track need apt dnf pacman why name found=0
    printf '\n== Programas\n'
    while read -r track need apt dnf pacman why; do
        if [ -z "$track" ] || ! wants "$track"; then continue; fi
        # Os prebuilts da ROM no workspace dispensam o LLVM da distribuição.
        case $need in clang | ld.lld | llvm-nm) [ -z "$(prebuilt clang)" ] || continue ;; esac
        if [[ $need == h:* ]]; then
            name="cabeçalho ${need#h:}"
            echo "#include <${need#h:}>" | cc -E - >/dev/null 2>&1 && continue
        else
            name=$need
            command -v "$need" >/dev/null && continue
        fi
        found=1
        lack "$name: $why"
        case $MANAGER in
        apt) PACKAGES+=("$apt") ;;
        dnf) PACKAGES+=("$dnf") ;;
        pacman) PACKAGES+=("$pacman") ;;
        esac
    done <<<"$NEEDS"
    [ "$found" -eq 1 ] || say OK "todos os programas das trilhas pedidas"
}

# Caminho do compilador que a etapa prebuilts baixou, ou nada.
prebuilt() {
    case $1 in
    clang) find "${WS:-/nada}/prebuilts/clang/host/linux-x86" -maxdepth 3 -path '*/bin/clang' 2>/dev/null ;;
    rustc) find "${WS:-/nada}/prebuilts/rust-toolchain/linux-x86" -maxdepth 3 -path '*/bin/rustc' 2>/dev/null ;;
    bindgen) find "${WS:-/nada}/prebuilts/clang-tools/linux-x86/bin" -maxdepth 1 -name bindgen 2>/dev/null ;;
    esac | sort | tail -n 1
}

compilers() {
    local name path version kernel=${WS:-/nada}/kernel/mainline/sm8250 out
    printf '\n== Compiladores\n'
    for name in clang rustc bindgen; do
        path=$(prebuilt "$name")
        [ -n "$path" ] || path=$(command -v "$name") || path=
        if [ -z "$path" ]; then
            case $name in
            rustc) lack "rustc: instale o rustup e rode 'rustup toolchain install 1.93.1 --component rust-src', ou use a etapa prebuilts" ;;
            bindgen) lack "bindgen: 'cargo install --locked bindgen-cli --version 0.72.1', ou use a etapa prebuilts" ;;
            esac
            continue
        fi
        version=$("$path" --version 2>/dev/null | head -n 1)
        say OK "$version em $path"
        if [ "$name" = rustc ] && [ ! -f "$("$path" --print sysroot)/lib/rustlib/src/rust/library/core/src/lib.rs" ]; then
            lack "rust-src do mesmo rustc: 'rustup component add rust-src'. Sem ele o Binder em Rust some da configuração"
        fi
    done
    if [ -z "$(prebuilt clang)" ]; then
        say AVISO "sem os prebuilts da ROM. O kernel compila, mas a prova final é com o Clang dela: tools/build_kernel.sh <workspace> prebuilts"
    fi
    # O próprio kernel diz se aceita este Rust. Este script dele só lê.
    if [ -x "$kernel/scripts/rust_is_available.sh" ] && command -v rustc bindgen clang >/dev/null; then
        if out=$(cd "$kernel" && RUSTC=rustc BINDGEN=bindgen CC=clang SRCARCH=arm64 srctree=. scripts/rust_is_available.sh 2>&1); then
            say OK "o kernel aceita este Rust e este bindgen"
        else
            lack "o kernel recusou o Rust do PATH: $(grep -m 1 '\*\*\* [A-Z]' <<<"$out" | sed 's/^\*\*\* //')"
        fi
    fi
}

repository() {
    local hooks state changed
    printf '\n== Este repositório\n'
    say OK "commit $(git -C "$KIT" rev-parse --short=12 HEAD 2>/dev/null || echo desconhecido)"
    changed=$(git -C "$KIT" status --porcelain 2>/dev/null | wc -l)
    [ "$changed" -eq 0 ] || say AVISO "$changed arquivo(s) sem commit: a build sai marcada como modificada"
    hooks=$(find "$(git -C "$KIT" rev-parse --path-format=absolute --git-path hooks 2>/dev/null || echo /nada)" -type f ! -name '*.sample' 2>/dev/null)
    [ -z "$hooks" ] || say AVISO "há hooks do Git ativos, e eles não vêm deste repositório: $hooks"
    if state=$(python3 -B "$KIT/tools/patches.py" check 2>&1); then
        say OK "série: $(tail -n 1 <<<"$state" | sed 's/^OK *//')"
    else
        lack "série com defeito: $(tail -n 1 <<<"$state")"
    fi
}

workspace() {
    local path head want out
    [ -n "${WS:-}" ] || return 0
    printf '\n== Workspace %s\n' "$WS"
    if [ -d "$WS/.repo" ]; then
        say OK "checkout do Android"
    elif [ -e "$WS/.r8q-so-kernel" ]; then
        say OK "só o kernel. Não serve para a ROM, que pede outra pasta"
    elif [ -d "$WS" ] && [ -n "$(ls -A "$WS")" ]; then
        lack "a pasta tem outros arquivos. Use uma vazia ou uma nova"
        return
    else
        say OK "vazio. Comece pela etapa fetch do build_kernel.sh ou pela etapa host do build_rom.sh"
        return
    fi
    for path in "${KERNEL_PROJECTS[@]}"; do
        head=$(git -C "$WS/$path" rev-parse HEAD 2>/dev/null) || {
            lack "$path não foi baixado"
            continue
        }
        want=$(python3 -B - "$LOCK" "$path" <<'PY'
import sys
import xml.etree.ElementTree as ElementTree
print(next((p.get("revision") for p in ElementTree.parse(sys.argv[1]).getroot().iter("project") if (p.get("path") or p.get("name")) == sys.argv[2]), ""))
PY
        )
        if git -C "$WS/$path" merge-base --is-ancestor "$want" HEAD 2>/dev/null; then
            say OK "$path parte do commit do manifesto, com $(git -C "$WS/$path" rev-list --count "$want..HEAD") patch(es) por cima"
        else
            lack "$path está em ${head:0:12} e não parte de ${want:0:12}, que é o do manifesto"
        fi
        [ -z "$(git -C "$WS/$path" status --porcelain 2>/dev/null | head -n 1)" ] || say AVISO "$path tem mudança sem commit, e o build para nele"
    done
    out=$(find "$WS/out-kernel" -maxdepth 1 -mindepth 1 -type d -printf '%f ' 2>/dev/null)
    [ -z "$out" ] || say OK "kernels guardados: $out"
}

servers() {
    local projects=() path out code list=()
    printf '\n== Servidores e commits\n'
    if [ -n "${R8Q_OFFLINE:-}" ]; then
        say AVISO "pulado por R8Q_OFFLINE"
        return
    fi
    if wants kernel || wants vm || wants rom; then projects=("${KERNEL_PROJECTS[@]}" build/soong prebuilts/clang/host/linux-x86); fi
    # O histórico destes três já foi reescrito uma vez.
    if wants rom; then projects+=(build/make vendor/lineage external/mesa packages/modules/Wifi); fi
    [ ${#projects[@]} -gt 0 ] || return 0
    for path in "${projects[@]}"; do list+=(--project "$path"); done
    out=$(python3 -B "$KIT/tools/check_remotes.py" --lock "$LOCK" "${list[@]}" 2>&1)
    code=$?
    while read -r path; do echo "       $path"; done <<<"$out"
    case $code in
    0) say OK "todos os commits fixados existem" ;;
    1)
        lack "algum commit sumiu do servidor. Não troque o SHA sem registrar a diferença: veja docs/COMPILAR-NA-MINHA-MAQUINA.md"
        ;;
    4) lack "algum servidor negou acesso: falta credencial, ou o repositório saiu do ar. O commit pode estar bem" ;;
    3)
        say REDE "algum servidor não respondeu. Pode ser proxy, DNS ou o próprio servidor. Nada indica que o commit sumiu"
        NETWORK=1
        ;;
    *) lack "o verificador parou: $(tail -n 1 <<<"$out")" ;;
    esac
}

phone() {
    local count
    printf '\n== Aparelho\n'
    command -v adb >/dev/null || return 0
    # Só a quantidade. O número de série não aparece.
    count=$(adb devices 2>/dev/null | awk 'NR > 1 && $2 == "device"' | wc -l)
    if [ "$count" -eq 1 ]; then say OK "um aparelho conectado e autorizado"; else say AVISO "$count aparelho(s) autorizados no adb. As medições pedem um"; fi
}

publishing() {
    local out
    printf '\n== Publicação\n'
    command -v gh >/dev/null || return 0
    [ -z "${R8Q_OFFLINE:-}" ] || return 0
    if out=$(gh api user --jq .login 2>&1); then
        say OK "o gh está autenticado"
    elif grep -qiE 'dial tcp|resolve|timeout|proxy|connection' <<<"$out"; then
        say REDE "o GitHub não respondeu"
        NETWORK=1
    else
        lack "o gh não está autenticado: rode 'gh auth login'. Nunca cole o token em chat, log ou repositório"
    fi
}

main() {
    local arg
    CHOSEN=() WS=
    for arg in "$@"; do
        case $arg in
        -h | --help)
            sed -n '4,/^set /{/^set /d;s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}"
            exit 0
            ;;
        esac
        if [[ " ${TRACKS[*]} " == *" $arg "* ]]; then
            CHOSEN+=("$arg")
        elif [ -z "$WS" ] && [[ $arg == */* ]]; then
            WS=$(realpath -m "$arg")
        else
            echo "ERRO   não conheço a trilha $arg. Para uma pasta, escreva ./$arg" >&2
            exit 2
        fi
    done
    [ ${#CHOSEN[@]} -gt 0 ] || CHOSEN=(kernel vm rom)
    LOCK=$(find "$KIT/manifests/lock" -name '*.xml' | sort | tail -n 1)

    local ID='' ID_LIKE='' PRETTY_NAME=''
    # shellcheck source=/dev/null
    [ ! -r "${R8Q_OS_RELEASE:-/etc/os-release}" ] || . "${R8Q_OS_RELEASE:-/etc/os-release}"
    DISTRO=${PRETTY_NAME:-distribuição desconhecida}
    case " $ID $ID_LIKE " in
    *" debian "* | *" ubuntu "*) MANAGER=apt ;;
    *" fedora "* | *" rhel "*) MANAGER=dnf ;;
    *" arch "*) MANAGER=pacman ;;
    *) MANAGER= ;;
    esac

    machine
    programs
    if wants kernel || wants vm; then compilers; fi
    repository
    workspace
    servers
    if wants aparelho; then phone; fi
    if wants publicar; then publishing; fi

    printf '\n== Resultado: %s\n' "${CHOSEN[*]}"
    if [ ${#PACKAGES[@]} -gt 0 ]; then
        mapfile -t PACKAGES < <(printf '%s\n' "${PACKAGES[@]}" | sort -u)
        echo "Para instalar o que falta em $DISTRO, rode você mesmo:"
        case $MANAGER in
        apt) echo "    sudo apt-get install --no-install-recommends ${PACKAGES[*]}" ;;
        dnf) echo "    sudo dnf install ${PACKAGES[*]}" ;;
        pacman) echo "    sudo pacman -S --needed ${PACKAGES[*]}" ;;
        esac
    fi
    if [ "$MISSING" -eq 1 ]; then
        echo "Falta alguma coisa, veja as linhas FALTA."
        exit 1
    fi
    if [ "$NETWORK" -eq 1 ]; then
        echo "A máquina está pronta. Só a rede falhou, veja as linhas REDE."
        exit 3
    fi
    echo "Pronto."
}

main "$@"
