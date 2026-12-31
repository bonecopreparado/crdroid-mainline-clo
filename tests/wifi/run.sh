#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Roda no host a troca da wlan0 entre a conexão e o hotspot, em um aparelho sem HAL de Wi-Fi.
# Os métodos saem do WifiNative.java da árvore. O resto do Android é substituído.
#
# uso: tests/wifi/run.sh <checkout de packages/modules/Wifi>
set -euo pipefail

src=${1:?uso: $0 <checkout de packages/modules/Wifi>}/service/java/com/android/server/wifi/WifiNative.java
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

python3 - "$src" "$here/IfaceTest.java" "$tmp/IfaceTest.java" <<'PY'
import re
import sys

source, template = (open(path, encoding="utf-8").read() for path in sys.argv[1:3])


def block(start):
    """O trecho que começa em start e vai até a chave que o fecha."""
    if source.count(start) != 1:
        sys.exit(f"{sys.argv[1]}: esperava um só '{start}'")
    begin = source.index(start)
    depth = 0
    for at in range(source.index("{", begin), len(source)):
        depth += (source[at] == "{") - (source[at] == "}")
        if not depth:
            return source[begin : at + 1]


code = "\n".join(block(start) for start in (
    "public static class Iface {", "private static class IfaceManager {", "private void onInterfaceDestroyed(",
    "private String handleIfaceCreationWhenVendorHalNotSupported(", "private boolean handleIfaceRemovalWhenVendorHalNotSupported("))  # fmt: skip
code = re.sub(r"@IntDef\(.*?\)\s*@Retention\(.*?\)\s*public @interface IfaceType\{\}", "", code, flags=re.S)
code = re.sub(r"@(NonNull|Nullable|Iface\.IfaceType|IfaceType)\b", "", code)
open(sys.argv[3], "w", encoding="utf-8").write(template.replace("/* MÉTODOS */", code))
PY
javac -encoding UTF-8 -d "$tmp" "$tmp/IfaceTest.java"
java -Dstdout.encoding=UTF-8 -cp "$tmp" IfaceTest
