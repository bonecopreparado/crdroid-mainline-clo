# crDroid no Galaxy S20 FE Snapdragon (r8q) com Linux 7.4

Port **experimental e não oficial** do crDroid 13.2, com Android 17 e o kernel Linux 7.4.

> **Estado em 2/1/2027: o Android ainda não liga.** A ROM compila inteira, e o recovery com Linux 7.4 funciona em um SM-G781B, mas o bootloader da Samsung abre sempre o recovery. Não há ROM pronta para usar. **Comece por [docs/ESTADO.md](docs/ESTADO.md)**: o que foi provado, o que foi descartado, o próximo teste e como continuar.

- Esta branch usa as fontes de 31 de dezembro. O recorte anterior fica na branch `r8q-7.4-bringup`, [para comparar](docs/status.md#o-que-mudou-desde-o-recorte).
- A `main` é o controle, mas ainda sem as correções achadas no primeiro aparelho. Use esta branch. Ela acrescenta também [grupos de desempenho](docs/pr-performance.md), todos desligados por padrão.
- Mira o SM-G780G, o SM-G781B, o SM-G781N e o SM-G7810. Cada um ainda precisa da sua validação.
- **Não serve para o SM-G780F**, que é Exynos (`r8s`).
- Os seus dados ficam [sem criptografia](docs/recovery.md#seus-dados-ficam-sem-criptografia). Não use no telefone que guarda o que você não pode expor.
- Desbloquear o bootloader apaga tudo. Leia [docs/recovery.md](docs/recovery.md) antes de gravar qualquer coisa.

## O que tem aqui

| Pasta | Conteúdo |
| --- | --- |
| [manifests](manifests) | Os 33 projetos que o port acrescenta ao crDroid e o manifesto inteiro congelado por SHA |
| [patches](patches) | 140 patches em 12 projetos, 67 deles em grupos de desempenho desligados por padrão. O [series.json](patches/series.json) diz a origem, o motivo, o teste e como desfazer cada uma |
| [tools](tools) | Compilar, conferir imagens, coletar logs, copiar partições e medir |
| [tests](tests) | Testes sem rede, do produto, do kernel em VM e dos serviços corrigidos |
| [research](research) | Fontes fixadas, os dez forks comparados, os 385 commits do kernel, firmware e HALs |

O Android, o firmware da Samsung e as imagens **não** entram no repositório.

| Página | Responde |
| --- | --- |
| [ESTADO.md](docs/ESTADO.md) | **Onde o projeto parou e como continuar** |
| [status.md](docs/status.md) | O que funciona, o que falta e em quais versões |
| [boot.md](docs/boot.md) | O que o bootloader espera e o que o ZIP grava |
| [recovery.md](docs/recovery.md) | O que copiar antes, quando parar e como voltar |
| [diagnosis.md](docs/diagnosis.md) | Por onde começar quando não inicia |
| [kernel-7.4.md](docs/kernel-7.4.md) | De onde vem cada série do kernel e o que foi corrigido |
| [hal-matrix.md](docs/hal-matrix.md) | Quem faz cada função e em que estado está |
| [performance.md](docs/performance.md) | O que já vem ligado, os perfis e como medir |
| [COMPILAR-NA-MINHA-MAQUINA.md](docs/COMPILAR-NA-MINHA-MAQUINA.md) | Do zero ao relatório, só o kernel ou a ROM inteira |
| [RESEARCH-7.4.md](docs/RESEARCH-7.4.md) | Os grupos de desempenho do kernel: origem, medidas na VM, recusados e por quê |
| [THINLTO.md](docs/THINLTO.md) | Kernel com ThinLTO sem perder o Binder, e por que o Mesa recusa |
| [OC-R8Q.md](docs/OC-R8Q.md) | Os tetos de CPU, GPU, cache e RAM, e o laboratório da GPU |
| [ci.md](docs/ci.md) | O que roda no GitHub e o risco de ter uma máquina de build |
| [PORTS.md](research/PORTS.md) | Cada commit portado, recusado ou já integrado |
| [FIRMWARE.md](research/FIRMWARE.md) | Os arquivos fechados, de onde vêm e com que licença |

## Conferir sem compilar

Em um Ubuntu 24.04, sem rede e em menos de um minuto:

```bash
sudo apt-get install device-tree-compiler lz4
```

```bash
python3 tests/run.py
```

O produto inteiro também pode ser resolvido sem baixar a ROM. Este baixa só makefiles, em commits fixos, e pede `git`, `make`, `g++` e Go:

```bash
python3 tests/product/run.py ~/r8q-produto
```

## Compilar só o kernel

Cabe em 8 GB de RAM e 10 GB de disco, sem baixar o Android. Serve para testar um patch e comparar, não para instalar:

```bash
tools/doctor.sh ~/r8q-kernel kernel
```

```bash
tools/get_toolchain.sh ~/r8q-llvm && R8Q_LLVM=~/r8q-llvm tools/build_kernel.sh ~/r8q-kernel
```

O [guia](docs/COMPILAR-NA-MINHA-MAQUINA.md) tem o resto: candidatos, VM, KASAN e a comparação com a ROM.

## Compilar a ROM

Precisa de Linux x86-64, 64 GB de RAM, 400 GB livres e acesso ao `android.googlesource.com`:

```bash
sudo apt-get install repo git git-lfs python3 curl zip unzip m4 make gcc flex bison bc perl cpio zlib1g-dev libelf-dev libdw-dev libssl-dev ninja-build pkg-config python3-mako python3-yaml
```

```bash
tools/build_rom.sh ~/r8q
```

O script para no primeiro erro. Depois de corrigir, siga da etapa que falhou:

```bash
tools/build_rom.sh ~/r8q images rom check report
```

| Etapa | O que faz |
| --- | --- |
| `host` | Confere programas, RAM e disco |
| `init` | Cria o checkout com o manifesto congelado |
| `sync` | Baixa os projetos e confere os SHAs |
| `patch` | Aplica a série. Um conflito para tudo |
| `product` | Confere o produto, compila a política SELinux e monta o grafo da build |
| `images` | Kernel, DTBO, boot e recovery |
| `rom` | O ZIP |
| `check` | Confere `.config`, módulos, imagens, `super`, HALs e a OTA |
| `report` | Separa o que pode ser público do que é privado |

| Variável | Efeito |
| --- | --- |
| `R8Q_SOURCE=branch` | Usa a ponta da `17.0` em vez do manifesto congelado |
| `R8Q_VARIANT=user` | Compila `user`. O padrão é `userdebug` |
| `R8Q_VARIANT=lab` | Abre um console root. Só para [diagnóstico](docs/diagnosis.md#a-variante-de-laboratório) |
| `R8Q_PROFILE=extreme-sustained` | Um dos [seis perfis](docs/performance.md#perfis). O padrão é `reference` |
| `R8Q_GROUPS="udfps ims"` | Liga grupos opcionais, além dos do perfil |
| `R8Q_BUILD_JOBS=12` | Limita a compilação, se faltar RAM |

A saída fica em `out`. Ao trocar de perfil, a anterior é guardada em `out-<variante>-<perfil>-<id>`, então um não suja o outro.

| Grupo | O que muda |
| --- | --- |
| `udfps` | Escurece a tela só durante o toque no leitor de digitais |
| `camera-labels` | Nome e ordem das lentes no app de câmera |
| `ims` | VoLTE: disponibilidade e áudio da ligação |
| `shader-cache` | Cache de shaders maior. [Experimento](docs/performance.md#perfis) |
| `power-hints` | Dicas curtas de CPU. [Experimento](docs/performance.md#perfis) |
| `blur` | Desfoque atrás das janelas. [Custa GPU](docs/performance.md#o-desfoque) |
| `sched-*`, `cpu-*`, `binder-prio`, `zram-lz4`, `mglru-fg`, `gpu-*`, `rust-inline`, `thinlto` | Kernel. [O que cada um faz](docs/RESEARCH-7.4.md#o-que-entrou-e-o-que-caiu) |

O script não publica, não assina com chave sua e não toca em aparelho nenhum. Sem chaves próprias, a ROM sai com a [chave pública de teste](docs/recovery.md#a-assinatura-da-build).

## Patches

Ver o que está aplicado, e desfazer um projeto:

```bash
tools/patches.py status --workspace ~/r8q
```

```bash
tools/patches.py revert --workspace ~/r8q --project external/mesa
```

Cada patch novo precisa de um arquivo em `patches/<projeto>/` e de uma entrada em `patches/series.json` com origem, decisão, motivo, teste e reversão. Um patch com base trocada, hash diferente ou conflito é recusado, sem aplicação parcial:

```bash
tools/patches.py check
```

## Quando algo falhar

Comece por [diagnosis.md](docs/diagnosis.md). O coletor mascara IMEI, número de série e outros dados **antes** de gravar:

```bash
tools/collect_logs.py --out logs --alias r8q-a
```

Leia os arquivos antes de enviar, e mande só [o mínimo](docs/diagnosis.md#o-mínimo-para-pedir-ajuda).

## Licença

O que foi escrito aqui é [Apache-2.0](LICENSE). Cada patch segue a licença do projeto que ele altera, por exemplo a GPL-2.0 no kernel.

Este port parte do trabalho da [Vanadium](https://gitlab.com/vanadium-oss/sm8250), do [samsung-sm8250-aosp-mainline](https://github.com/samsung-sm8250-aosp-mainline), do [me-cafebabe-aosp-mainline](https://github.com/me-cafebabe-aosp-mainline), do [LineageOS](https://github.com/LineageOS) e do [crDroid](https://github.com/crdroidandroid). Os problemas daqui não são deles: relate neste repositório.
