# ThinLTO no kernel e no Mesa

**Situação em 2027-01-01**

**Veredito:** o kernel com ThinLTO **compila, liga na VM e mantém Rust, Binder, CFI, MODVERSIONS e a recusa de módulo estranho**, com um patch próprio de três arquivos. Sem o patch, pedir ThinLTO desliga o Binder sem avisar, e a ROM não inicia. Ganho no telefone: ninguém mediu. O texto do kernel cresce 2,2% e a folga antes do DTB cai 1 MiB, então o grupo `thinlto` fica fora de todos os perfis até ganhar em um par A/B no aparelho.

No Mesa a resposta é não. O projeto recusa LTO na configuração e diz que ele quebra o driver ao acaso.

## Resumo das cinco execuções

| Execução | O que mudou | Resultado |
|---|---|---|
| T0, controle | nada | aprovado: 64 regras, 99 verificações na VM |
| T1, pedido simples | `CONFIG_LTO_CLANG_THIN=y`, sem patch | **reprovado antes de compilar**: some o Rust, o Binder e o GENDWARFKSYMS |
| T2, com o patch | o mesmo pedido mais o patch `0064` | aprovado: 17.024 símbolos com o mesmo CRC do T0, 99 verificações na VM |
| T3, Mesa/Turnip | `b_lto=true`, `b_lto_mode=thin` | **recusado pelo Mesa**. Forçado, compila, cresce 10% e passa nos testes do compilador de shaders |
| T4, AutoFDO | nada, só o coletor | sem perfil deste aparelho, a opção fica desligada |

## T0: o controle

Mesma configuração do build da ROM, com os dez fragmentos na ordem do `BoardConfig.mk`. Clang e LLD 22.1.8, rustc 1.93.1, bindgen 0.72.1, pahole 1.25. A ROM usa o `clang-r596125` do Google. O ThinLTO foi conferido só com o `clang-r584948`, [abaixo](#com-o-clang-padrão-do-soong).

| Item | T0 | T2 | Diferença |
|---|---:|---:|---:|
| `Image`, em bytes | 27.828.736 | 28.877.312 | +3,77% |
| Kernel na memória | 28.377.088 | 29.425.664 | +3,70% |
| **Folga antes do DTB** | **4.096.000** | **3.047.424** | **−1.048.576** |
| `.text` | 17.606.064 | 17.999.280 | +2,23% |
| `.rodata` | 5.849.009 | 5.972.233 | +2,11% |
| Módulos | 275 | 275 | |
| Símbolos exportados | 17.024 | 17.024 | todos com o mesmo CRC |
| Avisos do compilador | 0 | 0 | |
| Compilação limpa, 4 vCPU, uma por vez | 522 s | 894 s | +71% |
| Maior processo | 1,6 GB | 4,0 GB, no elo do `vmlinux` | |
| Instruções para uma página sair e voltar da zram, na VM | 32.271 e 15.117 | 32.622 e 15.445 | +1,1% e +2,2% |

A última linha é a única medida de velocidade que tenho, e ela **piora**. É um caminho só, e a VM não vê cache de instruções.

A folga é o espaço entre o fim do kernel na memória e o DTB, que o cabeçalho v2 põe em `0x01f00000`. Ela pesa mais do que o tamanho da partição: a `boot.img` de 64 MiB sobra, esse intervalo não. O `kernel_report.py` reprova quando ele fica negativo.

O relato anterior de 41 verificações, texto 2,2% maior e perda de 960 KiB era de um kernel **sem MODVERSIONS**. Foi o jeito antigo de contornar o conflito, e não serve para a ROM. Os números daqui o substituem.

## T1: o que o Kconfig desliga sem avisar

`scripts/diffconfig` entre o T0 e o pedido simples:

```text
-RUST y
-ANDROID_BINDER_IPC_RUST y
-ANDROID_BINDER_DEVICES "binder,hwbinder,vndbinder"
-GENDWARFKSYMS y
 GENKSYMS n -> y
 LTO_NONE y -> n
 LTO_CLANG_THIN n -> y
```

A corrente é esta, no [v7.4](https://github.com/torvalds/linux/tree/87b69755cfd30f028f8f8822a7f1ea88036f7d88) e igual no fork:

1. [`kernel/module/Kconfig`](https://github.com/torvalds/linux/blob/87b69755cfd30f028f8f8822a7f1ea88036f7d88/kernel/module/Kconfig#L189-L195): `GENDWARFKSYMS` pede `!LTO`, porque lê DWARF de objeto ELF e o LTO gera bitcode.
2. [`init/Kconfig`](https://github.com/torvalds/linux/blob/87b69755cfd30f028f8f8822a7f1ea88036f7d88/init/Kconfig#L2060-L2072): `RUST` pede `!MODVERSIONS || GENDWARFKSYMS`.
3. `drivers/android/Kconfig` **do fork**: o único Binder é o `ANDROID_BINDER_IPC_RUST`.

O `kernel.mk` do crDroid tem `KERNEL_LTO=thin`, que cai no mesmo buraco. O [kernel-policy.json](../research/kernel-policy.json) agora exige `RUST`, `ANDROID_BINDER_IPC_RUST` e `GENDWARFKSYMS`, e o build para antes de compilar. O teste negativo está em `tests/test_kernel_config.py`.

O `DEBUG_INFO_BTF` está desligado nesta configuração, então a versão do pahole não entra na conta. O CachyOS, no commit [`5da86c6e`](https://github.com/CachyOS/linux/commit/5da86c6e), só mexe na parte do BTF.

## T2: existe solução madura?

Não. O Google junta Rust, CFI, MODVERSIONS e GENDWARFKSYMS no `gki_defconfig` dos kernels 6.12, 6.18 e `android-mainline`, e em nenhum deles **liga o LTO**. Não há série publicada que combine os dois. As listas em `lore.kernel.org` e o LWN não abrem daqui, então pode existir uma discussão que não li.

O conflito tem uma causa só: falta um objeto com DWARF na hora de calcular a versão do símbolo. O Kbuild já resolve isso para arquivos em assembly, compilando um C à parte só para os tipos. O patch [`0064`](../patches/kernel/mainline/sm8250/0064-kbuild-Let-gendwarfksyms-calculate-symbol-versions-w.patch) faz o mesmo para C:

- Se o objeto é bitcode **e** exporta algum símbolo, compila a fonte mais uma vez sem LTO, calcula a versão e apaga esse objeto.
- Os auxiliares de Rust ficam fora do LTO. Os objetos de Rust são ELF, então nada seria embutido neles.
- A cláusula do Kconfig passa de `!LTO` para `!LTO || LTO_CLANG_THIN`. Ela existia porque faltava o objeto ELF, e agora ele existe. LTO completo continua recusado.

A prova de que isso não enfraquece nada é a igualdade com o controle: os tipos não dependem de LTO, então as versões têm que ser as mesmas. São **17.024 de 17.024**. Na VM, módulo com vermagic errado, com CRC errado ou sem CRC continua recusado, e a violação de CFI continua derrubando o kernel.

Ainda não foi para a lista do kernel. Se alguém for enviar, falta testar x86, que tem o `objtool` no caminho, e build com BTF.

### As linhas reais

Sem caminhos e sem as opções que não mudam:

```text
# cada arquivo C
clang -O2 -fstack-protector-strong -fsanitize=shadow-call-stack -flto=thin -fsplit-lto-unit -fvisibility=hidden -fsanitize=kcfi -g -c -o core.o core.c

# de novo, só se ele exporta símbolo. O gendwarfksyms lê este objeto, que é apagado em seguida
clang -O2 -fstack-protector-strong -fsanitize=shadow-call-stack -fsanitize=kcfi -g -c -o core.gendwarfksyms.o core.c

# o elo, onde o ThinLTO trabalha
ld.lld -EL -maarch64elf -z norelro -mllvm -import-instr-limit=5 -r -o vmlinux.o -T .tmp_initcalls.lds --whole-archive vmlinux.a
```

Nenhuma opção de processador além do `-march` que o próprio kernel escolhe. Com **todos** os grupos ligados junto com o ThinLTO, o pior caso, a folga antes do DTB ainda é de 2.981.888 bytes, também com o `clang-r584948`.

### Com o Clang padrão do Soong

**Não é o da ROM.** O crDroid troca para o `clang-r596125`. Com ele o controle tem a mesma `Image` e a mesma folga, sem aviso, mas o ThinLTO ainda não foi refeito.

Refiz o controle com `clang-r584948` e Rust 1.93.1, baixados pela etapa `prebuilts`:

| Item | LLVM 22.1.8 | `clang-r584948` |
|---|---:|---:|
| `Image`, em bytes | 27.828.736 | 27.828.736 |
| `.text` | 17.606.064 | 17.626.544 |
| **Folga antes do DTB** | **4.096.000** | **4.096.000** |
| Avisos do compilador | 0 | 0 |
| Compilação limpa, 4 vCPU | 522 s | 515 s |

Os 16.261 símbolos de C têm o mesmo CRC nos dois. Os 763 de Rust mudam de nome, porque o nome carrega a identidade do compilador. Um módulo de um não serve no kernel do outro.

### Repetir

```bash
R8Q_GROUPS=thinlto tools/build_kernel.sh ~/r8q-kernel fetch patch config build test report
```

O relatório compara sozinho com a última referência da mesma pasta. O elo pede 4 GB livres em um processo só.

## T3: Mesa e o resto da ROM

O que já tem ThinLTO e o que não tem:

| Parte | LTO hoje | De onde vem |
|---|---|---|
| Módulos de 64 bits do Android, como SurfaceFlinger e HWUI | ThinLTO com `-O3` no elo | `cc/lto.go` do Soong, padrão para o aparelho |
| Módulos de 32 bits e de host | não | o mesmo arquivo |
| Mesa e Turnip | **não** | compila por Meson, fora do Soong. O `mesa3d_cross.mk` só repassa as opções globais, e o LTO é por módulo |
| Kernel | não | este documento |

O Mesa 26.2.3 desta ROM recusa o pedido em [`meson.build`](https://github.com/samsung-sm8250-aosp-mainline/android_external_mesa/blob/f3ac9f68abcfa64688280c68c38faaa4cb2fccee/meson.build#L46-L54): `Building Mesa with LTO is not supported`. Só segue com `-Dallow-broken-lto=true`, que avisa: `This option may break your driver randomly!`

Forcei assim mesmo, com o Turnip compilado para o PC e o mesmo Clang:

| Turnip, `release` | Sem LTO | ThinLTO | Diferença |
|---|---:|---:|---:|
| `libvulkan_freedreno.so` sem símbolos, em bytes | 15.859.024 | 17.505.520 | +10,4% |
| `.text` | 14.950.337 | 16.593.072 | +11,0% |
| Testes do NIR, do ir3 e das partes comuns | 30 de 30 | 30 de 30 | |

Esses testes cobrem o compilador de shaders, sem GPU. Passar neles não desmente o aviso do projeto.

**Decisão:** não ligar. Um driver de vídeo que falha ao acaso custa mais do que qualquer porcento de CPU, e o próprio projeto rejeita relato de defeito dessas builds. Otimização seletiva fica para depois de um trace apontar a função quente.

Se um dia o Mesa mudar, a linha para a ROM é `BOARD_MESA3D_MESON_ARGS += -Db_lto=true -Db_lto_mode=thin`.

## T4: AutoFDO

O kernel 7.4 aceita AutoFDO em arm64, com o rastreio do ETM ou do SPE. O Snapdragon 865 não tem SPE. Tem ETM: o `sm8250.dtsi` descreve as oito unidades e o destino na RAM, e o port deixa tudo sem driver.

| Peça | Estado |
|---|---|
| Kernel que grava | grupo `afdo-collect`, só para laboratório. A configuração resolve com CoreSight e `AUTOFDO_CLANG`, e os arquivos do ETM e do escalonador compilam sem aviso. A imagem inteira não foi compilada |
| Coletor | [`tools/afdo.py`](../tools/afdo.py), testado no host com um aparelho de mentira |
| Uso na ROM | o `kernel.mk` do crDroid aceita `TARGET_KERNEL_CLANG_AUTOFDO_PROFILE` |
| Perfil deste aparelho | **não existe** |

Dois riscos, nesta ordem:

1. Aparelho de loja costuma ter o fusível de depuração queimado. Aí o primeiro acesso ao ETM pode travar o boot. Teste só com a `boot.img` anterior pronta para voltar.
2. Treinar e medir com a mesma cena prova só que o compilador decorou a cena. Grave cortina, abertura de apps e câmera. Meça o ganho em um jogo.

```bash
tools/afdo.py check
```

```bash
tools/afdo.py collect --alias r8q-a --scene cortina --seconds 60 --out ~/r8q-afdo --recorder "$ANDROID_NDK/simpleperf/bin/android/arm64/simpleperf"
```

Não usei perfil de outro aparelho nem o do Google: ele é de outro kernel e outra carga.

## O que não foi feito, de propósito

- Nenhum `-march=native`, `-Ofast` ou `-O3` global.
- Nenhuma checagem de módulo, vermagic ou CRC removida.
- `CFI_PERMISSIVE` continua só na variante de laboratório.
- LTO completo não foi ensaiado, e o patch não o libera.
