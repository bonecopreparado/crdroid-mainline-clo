#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mascara dados pessoais em logs, sem rede e sem gravar o original.

    tools/redact.py < log.txt > log-mascarado.txt

O mesmo valor recebe sempre o mesmo rótulo dentro de uma execução, então ainda
dá para seguir um aparelho ou uma rede ao longo do log. Na dúvida, mascara. Leia
o resultado antes de enviar: um filtro não substitui a leitura.
"""
import re
import sys

HEX = "0-9a-fA-F"
# A ordem importa: do mais específico para o mais geral.
RULES = [
    ("CHAVE", re.compile(r"-----BEGIN [A-Z ]*(?:PRIVATE KEY|CERTIFICATE)-----.*?(?:-----END [A-Z ]*-----|\Z)", re.S), 0),
    ("TOKEN", re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?"), 0),
    ("TOKEN", re.compile(r"(?i)\b(?:bearer|basic)\s+([A-Za-z0-9+/._~=-]{8,})"), 1),
    ("TOKEN", re.compile(r"(?i)\b(?:authorization|cookie|set-cookie|x-api-key)\s*[:=]\s*([^\r\n]+)"), 1),
    ("SEGREDO", re.compile(
        r"(?i)[\"']?\b[\w.-]*(?:passw(?:or)?d|passphrase|psk|presharedkey|secret|token|api[_-]?key|credential|otp|pin_?code|puk)[\w.-]*[\"']?"
        r"\s*[:=]\s*(\"[^\"\r\n]*\"|'[^'\r\n]*'|(?!null\b|true\b|false\b|none\b|\d{1,3}\b)[^\s,;)}\]]{4,})"), 1),
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b"), 0),
    ("URL", re.compile(r"\bhttps?://[^\s\"'<>)\]]+"), 0),
    ("SSID", re.compile(r"(?i)\b(?:b?ssid|networkname)\s*[:=]\s*(\"[^\"\r\n]*\"|'[^'\r\n]*'|(?!null\b|<)[^\s,;)}\]]+)"), 1),
    ("SERIAL", re.compile(
        r"(?i)(?:\b(?:ro\.|vendor\.|androidboot\.)[\w.]*(?:serialno|serial|\.did|ap_serial|cpuid|chipid|unique_no)\w*\]?"
        r"|\b(?:serial(?:no|[ _-]?number)?|android_id|gaid|gsf[_ ]?id|uuid|iccid|eid|meid|esn))\s*[:=]\s*\[?[\"']?([\w-]{6,})"), 1),
    ("LOCAL", re.compile(r"(?i)\b(?:lat(?:itude)?|lon(?:gitude)?|lng|alt(?:itude)?)[\"']?\s*[:=]\s*[\"']?(-?\d{1,3}\.\d+)"), 1),
    ("LOCAL", re.compile(r"(?i)\bLocation\[[^\]\r\n]*\]"), 0),
    ("LOCAL", re.compile(r"(?<![\d.])-?\d{1,2}\.\d{4,},\s*-?\d{1,3}\.\d{4,}"), 0),
    ("CELULA", re.compile(r"(?i)\bm?(?:ci|nci|eci|cid|tac|lac|pci|psc|basestationid|networkid|systemid)\s*=\s*(\d{2,})"), 1),
    ("MAC", re.compile(rf"(?<![{HEX}:])(?:[{HEX}]{{2}}[:-]){{5}}[{HEX}]{{2}}(?![{HEX}:])"), 0),
    ("ICCID", re.compile(r"(?<!\d)89\d{16,18}[\dFf]?(?!\d)"), 0),
    ("IMEI", re.compile(r"(?<!\d)\d{2}[- ]\d{6}[- ]\d{6}[- ]\d{1,2}(?!\d)"), 0),
    ("IDENT", re.compile(r"(?<!0x)(?<![\d.])\d{14,17}(?![\d.])"), 0),
    ("TELEFONE", re.compile(r"(?i)\b(?:tel|sip|sms|smsto):\+?[\d()-]{5,}"), 0),
    ("TELEFONE", re.compile(r"(?i)\b(?:msisdn|line1number|phone_?number|number|address|dial\w*|caller\w*)[\"']?\s*[:=]\s*[\"']?(\+?\d[\d ()-]{6,})"), 1),
    ("TELEFONE", re.compile(r"(?<![\w+])\+\d{1,3}[ -]?\(?\d{2,3}\)?[ -]?\d{4,5}[ -]?\d{4}(?!\d)"), 0),
    ("IPV6", re.compile(rf"(?<![{HEX}:.])(?!(?:fe80|ff0\d)::?)(?:[{HEX}]{{1,4}}:){{3,7}}(?::?[{HEX}]{{1,4}})(?::[{HEX}]{{1,4}})*(?![{HEX}:])"), 0),
    ("IPV4", re.compile(r"(?<![\d.])(?!0\.|127\.|255\.)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"), 0),
]


class Redactor:
    def __init__(self, known=()):
        """`known` traz valores já lidos do aparelho, como o número de série."""
        self.labels, self.counts = {}, {}
        self.known = sorted({k for k in known if len(k) >= 6}, key=len, reverse=True)

    def label(self, kind, value):
        key = (kind, value.strip("\"'").lower())
        if key not in self.labels:
            self.labels[key] = f"<{kind}-{sum(1 for k, _ in self.labels if k == kind) + 1}>"
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return self.labels[key]

    def text(self, text):
        for value in self.known:
            text = re.sub(re.escape(value), lambda m: self.label("SERIAL", m.group()), text, flags=re.I)
        for kind, pattern, group in RULES:
            def swap(m, kind=kind, group=group):
                value = m.group(group)
                if re.fullmatch(r"[\"']?<[A-Z0-9]+-\d+>[\"']?", value):
                    return m.group()
                start, end = m.start(group) - m.start(), m.end(group) - m.start()
                return m.group()[:start] + self.label(kind, value) + m.group()[end:]
            text = pattern.sub(swap, text)
        return text


def main():
    if len(sys.argv) > 1:
        print(__doc__)
        return 0 if sys.argv[1] in ("-h", "--help") else 2
    r = Redactor()
    sys.stdout.write(r.text(sys.stdin.buffer.read().decode("utf-8", "replace")))
    print("mascarados: " + (", ".join(f"{k} {n}" for k, n in sorted(r.counts.items())) or "nada"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
