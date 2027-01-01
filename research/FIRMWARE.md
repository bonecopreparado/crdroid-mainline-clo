# Firmware e blobs

O que o port usa e que não é código aberto. **Nenhum destes arquivos está neste repositório**, e nenhum pode ser publicado enquanto a licença não for resolvida. Conferido em 2026-12-31.

| Grupo | Origem | Licença |
|---|---|---|
| GPU, leitor de digital e alto-falantes, 18 arquivos | [r8q-firmware](https://gitlab.com/vanadium-oss/sm8250/samsung/r8q/Mainline/AOSP/android_vendor_samsung_r8q-firmware/-/tree/649a30788f4d1bf8d190f722ce0b42d9702133bc) | **Nenhuma no repositório.** São da Samsung e da Cirrus Logic |
| Wi-Fi e GPU, 5 arquivos | `firmware/` da árvore do r8q | Redistribuição permitida. São idênticos aos do [linux-firmware](https://gitlab.com/kernel-firmware/linux-firmware/-/tree/9a2a3333228a853a6e1f0fbb4ce0176335c337df) |
| Bluetooth, 2 arquivos | `firmware/` da árvore do r8q | **Não comprovada.** Não batem com nenhuma das quatro versões que o linux-firmware publicou |
| Modem, ADSP, SLPI e vídeo | Partições do próprio aparelho | Não saem do aparelho |
| Tabelas de registro do IMX555 | [imx555-regs.h](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/blob/cb117b4283a5a5302975430a9eddfed0175b78aa/drivers/media/i2c/imx555-regs.h), no kernel | **Não comprovada.** O arquivo diz que foram extraídas do firmware de câmera da Samsung |

Uma ROM compilada leva os três primeiros grupos dentro de `vendor`. Publicar o ZIP é redistribuir esses arquivos.

## Samsung, sem licença

| Arquivo | Bytes | SHA-256 |
|---|---|---|
| `adreno/a650_zap.b00` | 148 | `ec9b9d5a67456384809624b14a00d15d36297e5f2e75728504cd872bc95e0947` |
| `adreno/a650_zap.b01` | 6.712 | `4a47a673f0ffee0bb57be6d8e857d3d89c42aab79ed46e3db67fd72055044a68` |
| `adreno/a650_zap.b02` | 1.676 | `a415e5452fa8f597670a6e51010e97bfabca7d20fbce8044caed64d9d5873113` |
| `adreno/a650_zap.mbn` | 6.860 | `e7af43682bb73db3189bd4f773fb202579a19f26a4c917e5dee602eceb33192d` |
| `fingerprint/Android.bp` | 2.497 | `909f2e00c689e4cac801b55ed6a1c9ed56650f8f2239b97ae51782911b9fda12` |
| `fingerprint/gatekeeper.mdfpp.so` | 67.745 | `456a52b3754b5f19db813427dc407dee02e4daace89e5e1a463ea512732dbb0a` |
| `fingerprint/libQSEEComAPI.so` | 71.233 | `44e01aaabb9eef3430aef4d06bb69e2564c506d160d2abcb10009428df181be0` |
| `fingerprint/libbauthserver.so` | 505.968 | `8a5e85ddd87417de4a261d246a9db692a86c4c768fea691a32eedf109b392c72` |
| `fingerprint/libbauthtzcommon.so` | 40.800 | `22e34af3fbde84bca2ca5f00ba988e49f29936706495393c2456e261579447ca` |
| `fingerprint/libegis_fp_normal_sensor_test.so` | 22.056 | `2528a608f641dddc6a574139633825c2c7b55f02f09a3abf9bb951c78dc0d76d` |
| `fingerprint/libgf_in_system_lib.so` | 55.080 | `4342287597d495c15fac8053a0361a5470dd8531464d3fabf13f9324601ce40e` |
| `fingerprint/libqfp_sensortest.so` | 67.240 | `6b7d28b853005dd9b593633dbb8bf84118c5b2e4357f58003f6bcb1c00ffee28` |
| `fingerprint/libsynaFpSensorTestNwd.so` | 39.064 | `3a97dec8137f41ce9758d39e3d5026600e19f8498ec1194453af8ac1cff8d4f0` |
| `speaker/cirrus/cs35l41-dsp1-spk-prot-r8q-left.bin` | 4.216 | `ce13ce5b8eee57a41388624ec82202167c9f1c65510424a0dd3393636e1c9210` |
| `speaker/cirrus/cs35l41-dsp1-spk-prot-r8q-left.wmfw` | 31.780 | `e3c60f841f3d9043f3a942befe9cdebd1da3dd0a0dfac54dbf4713d07a5e77f9` |
| `speaker/cirrus/cs35l41-dsp1-spk-prot-r8q-right.bin` | 4.216 | `07dfd71538a8d3e504dfab965c65a6f2f5bb775a4503f74d5ddcd7c987b6b7bf` |
| `speaker/cirrus/cs35l41-dsp1-spk-prot-r8q-right.wmfw` | 31.780 | `e3c60f841f3d9043f3a942befe9cdebd1da3dd0a0dfac54dbf4713d07a5e77f9` |
| `speaker/soundbooster.bin` | 18.092 | `533356b82966862cb69e02e93573cd0ab0ab9526477229eea75682631786b2b9` |

- Os arquivos existem de verdade, não são ponteiros do Git LFS.
- As oito bibliotecas são arm64. Nada aqui precisa de 32 bits.
- `gatekeeper.mdfpp`, `libQSEEComAPI`, `libbauthserver` e `libbauthtzcommon` só estão alinhadas a 4 KiB. São elas que obrigam `PRODUCT_CHECK_PREBUILT_MAX_PAGE_SIZE := false`. O kernel do port usa páginas de 4 KiB, então elas carregam.
- O TrustZone confere a assinatura do `a650_zap` antes de liberar a GPU. O linux-firmware publica outro, para as placas da Qualcomm. Ninguém testou aqui se este aparelho o aceita.
- Os arquivos `cs35l41-…` protegem os alto-falantes. O autor das árvores os tirou da partição `vendor` original e trocou o nome. `soundbooster.bin` é um recorte do `Speaker_cal.acdb` da mesma partição.
- A calibração de fábrica não está ali. Cada aparelho tem a sua, na partição `sec_efs`.
- O repositório também traz a pasta `dolby/`, da Dolby e da Samsung. O port não a instala.

Para não depender desse repositório, a árvore do r8q tem um extrator. Ele tira as bibliotecas da digital de uma cópia do `vendor` do seu próprio firmware e recusa outro aparelho:

```bash
device/samsung/r8q/fingerprint/extract.py CAMINHO_DA_COPIA
```

O extrator não cobre o `a650_zap` nem os alto-falantes.

## Wi-Fi e GPU, iguais ao linux-firmware

| Arquivo | Bytes | SHA-256 |
|---|---|---|
| `ath11k/QCA6390/hw2.0/amss.bin` | 3.628.672 | `8ab2a06422e3989012df423bb6a156fde2c3feb4cd5db4c5d3588f674dc872ff` |
| `ath11k/QCA6390/hw2.0/board-2.bin` | 231.980 | `4aa9f0fe15e9e2b6f9bb13b7187ed8ce035d9d46fb65fac5d5eba2c4e7edc091` |
| `ath11k/QCA6390/hw2.0/m3.bin` | 266.684 | `1921d25edb52f90a7a0acc7275861e14399f904d579aae9f7ab1c4d28533fad6` |
| `qcom/a650_gmu.bin` | 41.548 | `df79fa8482fcc7587bb239b9c9e2b24bce4729893b990fe3f82b30da8175b01c` |
| `qcom/a650_sqe.fw` | 31.964 | `c863ceac3a823af215205d7803776bfdc68098c2c2a5d2fd05b4aa77cd336b4b` |

## Bluetooth, sem origem comprovada

| Arquivo | Bytes | SHA-256 |
|---|---|---|
| `qca/htbtfw20.tlv` | 213.312 | `40f6f13b397999e6e43dfbe0ea6016b9d84eab6e5090345fb443248004a3c3dd` |
| `qca/htnv20.bin` | 5.950 | `b3ee40fd0063061d872e8459c084c0343b8c1a42702dd7dfcfc2044dd73d6ee6` |

O arquivo se identifica como `BTFM.HST.2.0.0.c3.1-00266-QCACHROMZ-1`. O do linux-firmware é `BTFM.HST.2.0.0-00943-QCACHROM-1`. Trocar pela versão publicada resolveria a licença, mas só um teste no aparelho diz se o Bluetooth continua funcionando.

## Antes de distribuir uma build

1. Conseguir permissão para os arquivos da Samsung, ou fazer a instalação buscá-los do próprio aparelho.
2. Resolver a origem do firmware de Bluetooth e das tabelas do IMX555.
3. Publicar o código-fonte exato do kernel e dos módulos, com a `.config`, e os avisos de licença.
