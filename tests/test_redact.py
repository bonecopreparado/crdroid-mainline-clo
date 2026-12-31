# SPDX-License-Identifier: Apache-2.0
"""Nada pessoal pode passar por tools/redact.py, e o que serve ao diagnóstico tem que ficar."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from redact import Redactor  # noqa: E402

# (linha, trechos que não podem sobrar). Todos os valores são inventados.
PRIVATE = [
    ("[ro.serialno]: [R5CN90ABCDE]", ["R5CN90ABCDE"]),
    ("[ro.boot.serialno]: [R5CN90ABCDE]", ["R5CN90ABCDE"]),
    ("[ro.boot.em.did]: [20450F0F0F0F0F0F]", ["20450F0F0F0F0F0F"]),
    ("androidboot.serialno=R5CN90ABCDE androidboot.ap_serial=0x0011223344556677", ["R5CN90ABCDE", "0011223344556677"]),
    ("RILJ: < DEVICE_IDENTITY {356938035643809, 3569380356438091}", ["356938035643809", "3569380356438091"]),
    ("imei 35-693803-564380-9 lido", ["35-693803-564380-9"]),
    ("IMSI=724051234567890", ["724051234567890"]),
    ("iccid: 89550312345678901234", ["89550312345678901234"]),
    ("sim id 8955031234567890123F ok", ["8955031234567890123F"]),
    ("dial number=+55 11 91234-5678", ["91234-5678"]),
    ("Intent { act=CALL dat=tel:11912345678 }", ["11912345678"]),
    ("chamada de +55 (11) 91234-5678 perdida", ["91234-5678"]),
    ("wlan0: associated with aa:bb:cc:dd:ee:0f", ["aa:bb:cc:dd:ee:0f"]),
    ("BT addr AA-BB-CC-DD-EE-0F", ["AA-BB-CC-DD-EE-0F"]),
    ('SSID: "Casa da Ana", BSSID: aa:bb:cc:dd:ee:0f', ["Casa da Ana", "aa:bb:cc:dd:ee:0f"]),
    ("ssid=CasaDaAna rssi=-50", ["CasaDaAna"]),
    ("Location[fused -23.550520,-46.633308 hAcc=12]", ["23.550520", "46.633308"]),
    ("latitude=-23.55052 longitude=-46.63331", ["23.55052", "46.63331"]),
    ("fix em -23.550520, -46.633308", ["23.550520", "46.633308"]),
    ("CellIdentityLte:{ mCi=123456789 mPci=321 mTac=54321 }", ["123456789", "=321", "54321"]),
    ("Authorization: Bearer abcdef123456.token", ["abcdef123456"]),
    ("Cookie: SID=segredo; HSID=outro", ["segredo", "outro"]),
    ("auth_token=ya29.a0AfH6SMB", ["ya29.a0AfH6SMB"]),
    ('psk="senha do wifi"', ["senha do wifi"]),
    ('{"password":"hunter2hunter2"}', ["hunter2hunter2"]),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2ln", ["eyJhbGciOiJIUzI1NiJ9"]),
    ("conta ana.silva+teste@example.com.br", ["ana.silva"]),
    ("GET https://example.com/u/123?sig=abc", ["example.com", "sig=abc"]),
    ("dhcp 192.168.15.42 gw 200.147.3.157", ["192.168.15.42", "200.147.3.157"]),
    ("addr 2804:14c:65:8d3e:1234:56ff:fe78:9abc/64", ["2804:14c:65", "9abc"]),
    ("-----BEGIN PRIVATE KEY-----\nMIIEvQ\nIBADAN\n-----END PRIVATE KEY-----", ["MIIEvQ", "IBADAN"]),
]
# Linhas que têm que sair idênticas.
TECHNICAL = [
    "[    1.234567] Linux version 7.4.0-r8q-crdroid+ (crdroid@r8q-unofficial) #1 SMP PREEMPT Thu Dec 31 00:00:00 UTC 2026",
    "[    2.000001] ufshcd-qcom 1d84000.ufshc: ufshcd_abort: Device abort task at tag 31",
    "[    3.141592] msm_dpu ae01000.display-controller: [drm:dpu_kms_hw_init:1200] dpu hardware revision:0x60000000",
    "[   12.345678] Internal error: Oops - CFI: 00000000f2008228 [#1]  SMP",
    "[   12.345679] pc : lkdtm_increment_int+0x0/0x28 lr : 0xffffffc0800b1c2c",
    "[ro.boot.verifiedbootstate]: [orange]",
    "[ro.product.device]: [r8q]",
    "[ro.adb.secure]: [1]",
    "avc:  denied  { read } for  pid=1234 comm=\"netbpfload\" name=\"/\" dev=\"bpf\" ino=1 scontext=u:r:bpfloader:s0 tcontext=u:object_r:fs_bpf:s0 tclass=dir permissive=0",
    "12-31 23:59:59.999  1000  1234  1234 E AndroidRuntime: java.lang.IllegalStateException: pin=3",
    "MemTotal:        5711816 kB",
    "androidboot.boot_devices=soc@0/1d84000.ufshc androidboot.hardware=r8q panic=30",
    "qcom-iommu 0x0000000080000000-0x00000000ffffffff size 2147483648",
    "address=0x1d84000 number of ports 2 usb 1-1.2",
    "Bluetooth: hci0: QCA controller version 0x02000200",
    "00:11:22 up 3 min, versão 1.2.3.4.5",
]


class Redact(unittest.TestCase):
    def test_dados_pessoais_somem(self):
        for line, secrets in PRIVATE:
            with self.subTest(line):
                out = Redactor().text(line)
                for secret in secrets:
                    self.assertNotIn(secret, out)

    def test_diagnostico_fica(self):
        for line in TECHNICAL:
            with self.subTest(line):
                self.assertEqual(Redactor().text(line), line)

    def test_mesmo_valor_mesmo_rotulo(self):
        out = Redactor().text("a aa:bb:cc:dd:ee:01\nb aa:bb:cc:dd:ee:02\nc AA:BB:CC:DD:EE:01\n")
        self.assertEqual(out, "a <MAC-1>\nb <MAC-2>\nc <MAC-1>\n")

    def test_valor_conhecido_em_qualquer_lugar(self):
        out = Redactor(known=["R5CN90ABCDE"]).text("usb 1-1: iSerial r5cn90abcde\n/data/R5CN90ABCDE.log\n")
        self.assertNotIn("abcde", out.lower())

    def test_segunda_passada_nao_muda_nada(self):
        r = Redactor()
        once = r.text("\n".join(line for line, _ in PRIVATE))
        self.assertEqual(r.text(once), once)


if __name__ == "__main__":
    unittest.main()
