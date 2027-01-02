<p align="center"><img src="https://raw.githubusercontent.com/bonecopreparado/crdroid-mainline-clo/perf/7.4-integration/docs/img/banner.svg" alt="crDroid com Linux 7.4 no Galaxy S20 FE. O recovery já liga, e o Android ainda não." width="100%"></p>

<p align="center">
<a href="https://github.com/bonecopreparado/crdroid-mainline-clo/actions/workflows/check.yml"><img alt="Conferência" src="https://github.com/bonecopreparado/crdroid-mainline-clo/actions/workflows/check.yml/badge.svg?branch=perf/7.4-integration"></a>
<a href="https://github.com/bonecopreparado/crdroid-mainline-clo/actions/workflows/kernel.yml"><img alt="Kernel" src="https://github.com/bonecopreparado/crdroid-mainline-clo/actions/workflows/kernel.yml/badge.svg?branch=perf/7.4-integration"></a>
<a href="https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/LICENSE"><img alt="Licença Apache-2.0" src="https://img.shields.io/badge/licen%C3%A7a-Apache--2.0-ff5a1f"></a>
</p>

<p align="center"><b>Português</b> · <a href="https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/README.en.md">English</a></p>

# crDroid com Linux 7.4 no Galaxy S20 FE

Port **experimental e não oficial** do crDroid 13.2, com Android 17, para o Galaxy S20 FE com Snapdragon 865 (`r8q`). Ele troca o kernel 4.19 da Samsung pelo **Linux 7.4**, com drivers abertos onde existem.

> [!WARNING]
> **O Android ainda não liga.** A ROM compila inteira, e o recovery com Linux 7.4 funciona em um aparelho de verdade, mas o bootloader da Samsung abre sempre o recovery. Não há ROM pronta para usar. Situação em **2 de janeiro de 2027**.

**Quer continuar o trabalho?** Comece por **[ESTADO.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/ESTADO.md)**: o próximo teste, o que já foi descartado e como compilar.

## Índice

[Onde estamos](#onde-estamos) · [O que funciona](#o-que-funciona) · [O problema aberto](#o-problema-aberto) · [Modelos](#modelos) · [Conferir e compilar](#conferir-e-compilar) · [Perfis](#perfis-de-desempenho) · [Como é feito](#como-é-feito) · [Documentação](#documentação) · [Ajudar](#como-ajudar) · [Créditos](#créditos-e-licença)

## Onde estamos

```mermaid
flowchart LR
    A["Bootloader da Samsung"] ==>|"abre sempre"| R["recovery<br/>Linux 7.4 liga"]
    A -.->|"não chega"| B["boot<br/>Linux 7.4"]
    B -.-> C["Android 17"]
    classDef ok fill:#ff5a1f,stroke:#ff5a1f,color:#190a0b
    classDef falta fill:none,stroke:#b98577,stroke-dasharray:4 4
    class A,R ok
    class B,C falta
```

| Etapa | Situação |
| --- | --- |
| Fontes fixadas, 1.284 projetos | ✅ pronto |
| ROM completa compilada | ✅ perfil `reference`, com todas as conferências aprovadas |
| Instalação do ZIP | ✅ terminou sem erro em um SM-G781B |
| Recovery com Linux 7.4 | ✅ liga no aparelho |
| **Android** | ⛔ **o bootloader não chega à partição `boot`** |
| Cada função no Android | ⚪ depende da anterior |
| Desempenho no aparelho | ⚪ nenhuma medida |

## O que funciona

✅ visto no aparelho, pelo recovery · 🟡 só em teste no computador · ⚪ só lido no código

| Área | Situação |
| --- | --- |
| Tela, toque e botões | ✅ |
| USB e ADB | ✅ |
| Armazenamento UFS e cartão SD | ✅ reconhecidos |
| Leitura da bateria: carga, tensão e temperatura | ✅ |
| Os 8 núcleos da CPU | ✅ ligam |
| Binder em Rust, escalonador, memória | 🟡 99 verificações do boot, 26 da CPU e 14 da memória em máquina virtual |
| Cache de shaders, digital, Wi-Fi e modem, em parte | 🟡 |
| GPU, vídeo, câmera, áudio, Bluetooth, NFC, GNSS, sensores | ⚪ |
| Ligação, dados móveis, VoLTE e suspensão | ⚪ |
| Carga completa, sem fio e reversa | ⚪ |

A lista inteira, com quem faz cada função, está na [matriz de HALs](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/hal-matrix.md).

<details>
<summary><b>O que já se sabe que vai ser diferente</b></summary>

- **Seus dados ficam sem criptografia.** Não use no telefone que guarda algo que você não pode expor.
- **Sem Widevine.** Serviços pagos de vídeo podem ficar em baixa resolução ou recusar.
- **Desbloquear o bootloader apaga tudo** e queima o Knox para sempre. Samsung Pay e Pasta Segura não voltam.
- **A build usa a chave de teste pública do AOSP.** Serve para testar, não para distribuir.

</details>

## O problema aberto

Em um SM-G781B que veio da One UI, todo reinício termina no recovery. O logo aparece **uma vez só**. Se o Android tentasse e caísse, apareceria duas.

<details>
<summary><b>O que já foi descartado</b></summary>

| Suspeita | O que se viu |
| --- | --- |
| `boot` mal gravado | o hash da partição é o do arquivo no ZIP |
| Verificação do `vbmeta` | desligada |
| Pedido de recovery na `misc` ou no PMIC | os dois vazios |
| Jeito de o nosso kernel reiniciar | sair pelo Download Mode dá no mesmo |
| Defeito só do nosso recovery | com o OrangeFox acontece igual |
| Volume para cima preso | o kernel não o vê apertado |

</details>

**Próximo teste:** gravar o U-Boot que o projeto original usava e ver se ele aparece na tela. Isso diz se o bootloader usa a partição `boot`. [Passo a passo](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/ESTADO.md#próximo-passo-o-teste-do-u-boot).

## Modelos

| Modelo | Situação |
| --- | --- |
| **SM-G781B** (5G) | recovery liga, Android não |
| SM-G781N, SM-G7810 (5G) e SM-G780G (4G) | mesmo alvo, ninguém testou |
| SM-G781U, V e W | não analisados. Não instale |
| **SM-G780F** | ⛔ **não serve: é Exynos** (`r8s`) |

## Conferir e compilar

**Só conferir**, sem compilar nem baixar o Android, em Ubuntu 24.04:

```bash
sudo apt-get install device-tree-compiler lz4
```

```bash
git clone -b perf/7.4-integration https://github.com/bonecopreparado/crdroid-mainline-clo && cd crdroid-mainline-clo && python3 tests/run.py
```

**Só o kernel**, com 8 GB de RAM e 10 GB de disco. Serve para testar um patch, não para instalar:

```bash
tools/get_toolchain.sh ~/r8q-llvm && R8Q_LLVM=~/r8q-llvm tools/build_kernel.sh ~/r8q-kernel
```

**A ROM inteira**, com 64 GB de RAM e 400 GB livres. O primeiro comando lista os pacotes que faltam:

```bash
tools/doctor.sh ~/android-r8q rom
```

```bash
R8Q_PROFILE=reference tools/build_rom.sh ~/android-r8q
```

<details>
<summary><b>As etapas da build</b></summary>

| Etapa | O que faz |
| --- | --- |
| `host` | confere programas, RAM e disco |
| `init` | cria o checkout com o manifesto congelado |
| `sync` | baixa os projetos e confere os SHAs |
| `patch` | aplica a série. Um conflito para tudo |
| `product` | confere o produto, compila a política SELinux e monta o grafo |
| `images` | kernel, DTBO, boot e recovery |
| `rom` | o ZIP |
| `check` | confere configuração, módulos, imagens, `super`, HALs e a OTA |
| `report` | separa o que pode ser público do que é privado |

O script para no primeiro erro. Corrija e siga da etapa que falhou, por exemplo `tools/build_rom.sh ~/android-r8q images rom check report`.

Se o `sync` parar em `not a valid SHA1`, rode `tools/fetch_pinned.py ~/android-r8q` e repita.

</details>

<details>
<summary><b>Variáveis e grupos opcionais</b></summary>

| Variável | Efeito |
| --- | --- |
| `R8Q_PROFILE=extreme-sustained` | um dos [seis perfis](#perfis-de-desempenho). O padrão é `reference` |
| `R8Q_GROUPS="udfps ims"` | liga grupos além dos do perfil |
| `R8Q_VARIANT=user` | compila `user`. O padrão é `userdebug` |
| `R8Q_VARIANT=lab` | console e ADB com root. Só para [diagnóstico](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/diagnosis.md#a-variante-de-laboratório) |
| `R8Q_SOURCE=branch` | usa a ponta do crDroid em vez do manifesto congelado |
| `R8Q_BUILD_JOBS=12` | limita a compilação, se faltar RAM |

| Grupo | O que muda |
| --- | --- |
| `udfps` | escurece a tela só durante o toque no leitor de digitais |
| `camera-labels` | nome e ordem das lentes no app de câmera |
| `ims` | VoLTE: disponibilidade e áudio da ligação |
| `blur` | desfoque atrás das janelas. Custa GPU |

</details>

O guia completo é o [COMPILAR-NA-MINHA-MAQUINA.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/COMPILAR-NA-MINHA-MAQUINA.md).

> [!CAUTION]
> Antes de gravar qualquer coisa, leia [recovery.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/recovery.md) e **guarde uma cópia do EFS**. O IMEI e a calibração são únicos, e o firmware oficial não os traz de volta.

## Perfis de desempenho

Todos desligados por padrão. **Nada foi medido em telefone:** a escolha veio de simulação em máquina virtual.

| Perfil | Para quê |
| --- | --- |
| `reference` | o controle. **Use este até o Android ligar** |
| `daily` | uso diário. Hoje é igual ao controle |
| `performance` | dicas curtas de CPU e cache de shaders |
| `extreme-burst` | pico curto, com mais consumo e calor |
| `extreme-sustained` | sessão longa de jogo |
| `oc-lab` | laboratório da GPU, um aparelho por vez |

<details>
<summary><b>O que a máquina virtual mostrou</b></summary>

| Grupo | Resultado na VM |
| --- | --- |
| `binder-prio` | quadros atrasados quando a interface chama um serviço em núcleo disputado: de 21,6 para 0,4% |
| `sched-proxy` | maior espera por um mutex do kernel, com o `cpu-shares`: de 203 para 14 ms |
| `cpu-rampup` | tempo até a frequência máxima: de 122 para 29 ms. Gasta mais em carga leve |
| `sched-bore` | quadros de jogo atrasados contra uma thread do próprio app: de 79 para 5%. Tira tempo do trabalho longo |
| `rust-inline` | 6,5% menos instruções por chamada do Binder |
| `sched-hz1000`, `sched-pelt` | recusados: pioraram outros casos |

Origem, método e o que foi recusado estão em [RESEARCH-7.4.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/RESEARCH-7.4.md).

</details>

## Como é feito

- **140 patches em 12 projetos.** Cada um traz origem, motivo, teste e como desfazer, em [series.json](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/patches/series.json).
- **Fontes congeladas por SHA**, em [manifests/lock](https://github.com/bonecopreparado/crdroid-mainline-clo/tree/perf/7.4-integration/manifests/lock), para a build de amanhã ser a de hoje.
- **286 testes sem rede**, mais os testes do kernel em máquina virtual.
- **Hipótese é dita como hipótese**, e o que não foi testado fica escrito.

```text
manifests/   projetos que o port acrescenta e o manifesto congelado
patches/     a série, por projeto
tools/       compilar, conferir imagens, diagnosticar, copiar partições e medir
tests/       testes sem rede, do produto, do kernel em VM e dos serviços
research/    fontes, kernel, firmware e HALs analisados
docs/        os guias
```

O Android, o firmware da Samsung e as imagens **não** entram no repositório.

## Documentação

| Para | Leia |
| --- | --- |
| **Saber onde parou e continuar** | [ESTADO.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/ESTADO.md) |
| Ver o estado de cada função | [status.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/status.md) |
| Compilar | [COMPILAR-NA-MINHA-MAQUINA.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/COMPILAR-NA-MINHA-MAQUINA.md) |
| Gravar e voltar com segurança | [recovery.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/recovery.md) |
| Descobrir por que não liga | [diagnosis.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/diagnosis.md) |
| Entender o que o bootloader espera | [boot.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/boot.md) |
| Ver o que mudou no kernel | [kernel-7.4.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/kernel-7.4.md) |
| Saber quem faz cada função | [hal-matrix.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/hal-matrix.md) |
| Perfis e medição | [performance.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/performance.md) |
| Pesquisa dos grupos do kernel | [RESEARCH-7.4.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/RESEARCH-7.4.md) |
| ThinLTO com Rust | [THINLTO.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/THINLTO.md) |
| Limites de CPU, GPU e RAM | [OC-R8Q.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/OC-R8Q.md) |
| O que roda no GitHub | [ci.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/ci.md) |
| Cada commit portado ou recusado | [PORTS.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/research/PORTS.md) |
| Arquivos fechados e licenças | [FIRMWARE.md](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/research/FIRMWARE.md) |

## Como ajudar

O que mais falta agora:

1. **Você usa AOSP em um S20 FE e ele volta sempre para o recovery?** Conte o que faz para o sistema ligar.
2. **Conhece o bootloader da Samsung no SM8250?** Diga o que ele consulta para escolher o recovery, e se aceita `boot` com cabeçalho versão 2 em uma ROM compilada.
3. **Tem um `r8q` só de testes?** Siga o [próximo teste](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/ESTADO.md#próximo-passo-o-teste-do-u-boot).

[Abra uma issue](https://github.com/bonecopreparado/crdroid-mainline-clo/issues). Antes de anexar um log, tire IMEI, número de série, MAC e nome de rede. **Nunca envie** cópias de `efs`, `sec_efs` ou `persist`.

## Créditos e licença

Este port parte do trabalho da [Vanadium](https://gitlab.com/vanadium-oss/sm8250), do [samsung-sm8250-aosp-mainline](https://github.com/samsung-sm8250-aosp-mainline), do [me-cafebabe-aosp-mainline](https://github.com/me-cafebabe-aosp-mainline), do [LineageOS](https://github.com/LineageOS) e do [crDroid](https://github.com/crdroidandroid). Grupos opcionais trazem código do [CachyOS](https://github.com/CachyOS), do [BORE](https://github.com/firelzrd/bore-scheduler) e do Android, com a autoria preservada. Os problemas daqui não são deles: relate neste repositório.

O que foi escrito aqui é [Apache-2.0](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/LICENSE). Cada patch segue a licença do projeto que altera, por exemplo a GPL-2.0 no kernel. Projeto sem ligação com a Samsung, o Google ou o crDroid. Boa parte do código e dos textos foi feita com ajuda do Claude.
