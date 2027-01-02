#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Mostra o que pode estar mandando o bootloader da Samsung para o recovery.
#
#     adb push why_recovery.sh /tmp/
#     adb shell sh /tmp/why_recovery.sh > why.txt
#
# Roda no recovery da variante de laboratório, que dá root. Só lê: não grava em partição nem em
# registrador. Não toca em EFS nem em persist. Esconde os números de série, mas leia antes de enviar.
# R é uma raiz falsa, só para o teste.
R=${R:-}
DBG=$R/sys/kernel/debug
BY=$R/dev/block/by-name
SERIAL=$(tr ' ' '\n' <"$R/proc/cmdline" | sed -n 's/^androidboot\.serialno=//p' | head -n 1)
MINE=

hide() {
    sed -E -e "s/${SERIAL:-semserial}/<SERIAL>/g" \
        -e 's/((serialno|ap_serial|[a-z_.]*did|cpuid|chipid|unique_no)=)[^ ]+/\1<ID>/g' \
        -e 's/[0-9]{15,}/<NUM>/g' -e 's/([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}/<MAC>/g'
}

# O toybox do recovery tem xxd. O od fica para quem não tem.
hex() { if command -v xxd >/dev/null; then xxd -g 1; else od -A x -t x1; fi | grep -vE '^[0-9a-f]+:? +(00 ){15}00'; }

# Oito bytes por vez, na ordem em que estão na memória.
words() {
    at=$1
    while [ "$at" -lt "$2" ]; do
        devmem "$(printf '0x%x' "$at")" 8 || return
        at=$((at + 8))
    done | sed -E 's/^0x//; s/^/0000000000000000/; s/.*(.{16})$/\1/; s/(..)(..)(..)(..)(..)(..)(..)(..)/\8\7\6\5\4\3\2\1/' | xxd -r -p
}

# O kernel da Samsung lê esta mesma memória no boot. Começa com contador, marca "LOGM", posição e posição anterior.
boot_log() {
    log=$(tr ' ' '\n' <"$R/proc/cmdline" | sed -n 's/^sec_log=//p' | head -n 1)
    if [ -z "$log" ] || [ ! -e "$R/dev/mem" ]; then
        echo "sem /dev/mem ou sem sec_log= na cmdline"
        return
    fi
    size=$((${log%@*})) base=$((${log#*@}))
    magic=$(devmem "$(printf '0x%x' $((base + 4)))" 4) index=$(($(devmem "$(printf '0x%x' $((base + 8)))" 4)))
    echo "endereço $log, marca $magic, posição $index"
    if [ $((magic)) -ne $((0x4d474f4c)) ]; then
        words "$base" $((base + 256)) | hex
        return
    fi
    last=$(((index % (size - 16) + 7) / 8 * 8)) first=0
    [ "$last" -le 49152 ] || first=$((last - 49152))
    words $((base + 16 + first)) $((base + 16 + last)) | tr -c '[:print:]\n\t' '.'
    echo
}

part() { printf '\n== %s\n' "$1"; }

main() {
    part "quem sou"
    id
    uname -r
    [ "$(id -u)" = 0 ] || echo "AVISO sem root: este não é o recovery de laboratório"

    part "cmdline"
    cat "$R/proc/cmdline"

    part "registradores do PMIC: 8f é o pedido de reinício, c0 a cf dizem por que ligou"
    if [ ! -d "$DBG/regmap" ]; then
        mount -t debugfs debugfs "$DBG" && MINE=1
    fi
    for d in "$DBG"/regmap/0-00.*; do
        [ -f "$d/registers" ] || continue
        echo "-- ${d##*/}"
        grep -E '^0*(8[0-9a-f]|c[0-9a-f]):' "$d/registers" | tr '\n' ' '
        echo
    done
    [ -z "$MINE" ] || umount "$DBG"

    part "log que o bootloader deixa na memória, só o final"
    boot_log

    part "misc, primeiros 2 KiB"
    dd if="$BY/misc" bs=2048 count=1 2>/dev/null | hex | head -n 40

    part "textos sobre reinício nas partições que o bootloader lê"
    for p in misc param steady persistent; do
        [ -e "$BY/$p" ] || continue
        echo "-- $p"
        strings -n 6 "$BY/$p" | grep -iE 'recover|reboot|boot_?mode|bootcmd' | cut -c1-120 | head -n 20
    done

    part "boot gravado: compare com o SHA256SUMS da ROM"
    dd if="$BY/boot" bs=4096 count=7859 2>/dev/null | sha256sum
    dd if="$BY/boot" bs=16 count=4 2>/dev/null | hex

    part "log do recovery"
    grep -viE 'battery info|File exists' "$R/tmp/recovery.log" | head -n 120

    part "dmesg deste boot"
    dmesg | grep -viE 'dummy regulator|dependency cycle|No battery|battery info' | head -n 900

    for f in "$R"/sys/fs/pstore/*; do
        [ -f "$f" ] || continue
        part "${f##*/}"
        grep -a -viE 'dummy regulator|dependency cycle|No battery|battery info' "$f"
    done
}

main 2>&1 | hide
echo
echo "== fim"
