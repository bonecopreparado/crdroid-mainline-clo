# Compilar na minha máquina

**Situação em 2027-01-01**

Dois caminhos. Comece pelo primeiro: ele acha quase todo defeito de patch em meia hora.

| | Só o kernel | ROM inteira |
|---|---|---|
| Para quê | testar um patch ou um grupo, comparar, rodar na VM | instalar no telefone |
| RAM | 8 GB. ThinLTO pede mais 4 | 64 GB |
| Disco | 2,2 GB de fontes, 3,5 por conjunto, e os compiladores: 1,7 do LLVM ou 7,7 do Google | 400 GB no começo, perto de 150 por `out-` a mais |
| Tempo | 9 minutos do zero ao relatório em 4 vCPU de servidor, 15 com ThinLTO, fora os downloads | não medido |
| Instala no telefone? | **não**: módulos, DTB e `boot.img` têm que sair da mesma build | sim |
| Já foi feito aqui? | sim, do zero ao relatório, também com o Clang da ROM | não. Faltam RAM e disco |

Tudo em Linux x86-64 e Bash. Cada bloco é um comando. Se um falhar, pare nele e vá para [Se falhar](#se-falhar).

## 1. Baixar e conferir

```bash
git clone --branch perf/7.4-integration https://github.com/bonecopreparado/crdroid-mainline-clo ~/r8q
```

```bash
cd ~/r8q && git log -1 --format='%H %s'
```

O SHA tem que ser o do último commit na página do PR. A `main` é a cópia do PR 2 e serve de controle.

Leia antes de executar: `tools/doctor.sh`, `tools/build_kernel.sh` e `tools/build_rom.sh`. Nenhum deles instala nada no sistema, grava no telefone ou publica.

```bash
python3 tests/run.py
```

## 2. O que falta nesta máquina

```bash
tools/doctor.sh ~/r8q-kernel kernel vm
```

Ele só lê. Diz a distribuição, RAM, disco, programas, cabeçalhos, compiladores, a série e se cada commit ainda existe no servidor. No fim mostra o comando de instalação para a sua distribuição. Para a ROM, troque por `rom`. Para o telefone, `aparelho`.

Na rede, três respostas pedem três providências:

| Resposta | Quer dizer | O que fazer |
|---|---|---|
| `SEM RESPOSTA` | rede, proxy ou servidor fora | tente depois. O commit está bem |
| `SEM ACESSO` | o servidor pediu login, ou o repositório saiu do ar | confira no navegador |
| `SUMIU` | o servidor respondeu e não tem mais o commit | [Commit que sumiu](#commit-que-sumiu) |

Em Ubuntu 24.04, a lista inteira das duas primeiras trilhas é esta. Foi a que usei:

```bash
sudo apt-get install --no-install-recommends git python3 make gcc flex bison bc perl cpio curl xz-utils libelf-dev libdw-dev libssl-dev qemu-system-arm gcc-aarch64-linux-gnu libc6-dev-arm64-cross device-tree-compiler secilc erofs-utils lz4
```

Em Fedora e Arch os nomes estão no doctor, e não testei lá.

## 3. Compiladores

A ROM usa o Clang do Google. Se o `android.googlesource.com` abre na sua rede, use o mesmo. São 7,7 GB e três minutos em rede de servidor:

```bash
tools/build_kernel.sh ~/r8q-kernel fetch prebuilts
```

As versões saem do Soong e do crDroid, que troca o Clang padrão: `clang-r596125` e Rust 1.93.1. Com eles o controle compila sem aviso e a `Image` tem o mesmo tamanho. A comparação de símbolos foi feita com o `clang-r584948`, o padrão do Soong: os 16.261 símbolos de C têm o mesmo CRC da build com o LLVM do projeto. Os 763 de Rust mudam só de nome, porque o nome carrega a identidade do compilador. Por isso não misture módulos de um com kernel do outro.

Se não abre, use o LLVM do projeto original, com versão e SHA-256 fixos. Foi com ele que a maior parte dos testes rodou:

```bash
tools/get_toolchain.sh ~/r8q-llvm
```

```bash
export R8Q_LLVM=~/r8q-llvm
```

Com os `prebuilts`, não defina `R8Q_LLVM`. O script acha sozinho.

## 4. Kernel rápido

O controle primeiro. Sem ele não há com o que comparar.

```bash
tools/build_kernel.sh ~/r8q-kernel
```

Isto baixa quatro projetos do manifesto congelado, aplica a série, gera a configuração com os fragmentos da ROM na mesma ordem, confere a política, compila `Image`, módulos e DTB, roda os testes da GPU e escreve o relatório. A saída fica em `~/r8q-kernel/out-kernel/reference-<id>`.

Agora um candidato. O relatório compara sozinho com a última referência:

```bash
R8Q_GROUPS=sched-bore tools/build_kernel.sh ~/r8q-kernel patch config build test report
```

Para o perfil inteiro:

```bash
R8Q_PROFILE=extreme-burst tools/build_kernel.sh ~/r8q-kernel patch config build test report
```

Atualizou este repositório com `git pull`? Repita da etapa `patch` em diante: os patches da versão antiga saem sozinhos.

Trocar de grupo desfaz o anterior e aplica o novo. Cada conjunto tem pasta própria, e o `<id>` muda com grupo, patch, revisão e compilador. Edição sua sem commit faz o script parar em vez de apagar.

### Os grupos

| Grupo | Exige | Conflita com |
|---|---|---|
| `sched-balance`, `sched-slice`, `sched-bore`, `sched-pelt`, `sched-hz1000` | - | nenhum |
| `cpu-rampup`, `cpufreq-fast`, `cpu-low-opps` | - | nenhum |
| `binder-prio`, `sched-proxy`, `rust-inline` | - | nenhum. O `rust-inline` pede um Clang que não seja mais velho que o LLVM do Rust |
| `cpu-shares` | `sched-proxy`, que entra junto | nenhum |
| `zram-lz4`, `mglru-fg`, `mm-prefetch` | - | nenhum |
| `gpu-fuse4`, `gpu-acd`, `gpu-bandwidth` | - | nenhum |
| `gpu-turbo` | `gpu-acd`, que entra junto | nenhum |
| `thinlto` | - | nenhum |
| `afdo-collect` | - | nenhum. Só laboratório |

O que cada um faz e por quê está em [RESEARCH-7.4.md](RESEARCH-7.4.md). Para juntar, separe por espaço: `R8Q_GROUPS="sched-bore binder-prio"`.

### Na VM

Roda o boot, a CPU do 865 simulada e a memória sob pressão. Não prova GPU, PMIC, RAM, painel nem bootloader.

```bash
tools/build_kernel.sh ~/r8q-kernel vm
```

Com KASAN, lockdep e kmemleak, em outra pasta:

```bash
tools/build_kernel.sh ~/r8q-kernel debug
```

Procura função chamada por ponteiro de outro tipo, que o CFI derruba:

```bash
tools/build_kernel.sh ~/r8q-kernel cfi
```

Use as mesmas variáveis `R8Q_PROFILE` e `R8Q_GROUPS` do build que quer testar.

### Comparar dois quaisquer

```bash
tools/kernel_report.py ~/r8q-kernel/out-kernel/<candidato> --base ~/r8q-kernel/out-kernel/<referência>
```

Olhe três linhas: **folga de boot**, símbolos com outro CRC e opções que mudaram. Folga negativa não liga.

## 5. ROM completa

Use outra pasta. A mínima não serve, e o script recusa.

```bash
tools/doctor.sh ~/android-r8q rom
```

Controle, por etapas, com log:

```bash
set -o pipefail; mkdir -p ~/r8q-logs; export R8Q_SOURCE=lock R8Q_VARIANT=userdebug R8Q_JOBS=4 R8Q_PROFILE=reference
```

```bash
tools/build_rom.sh ~/android-r8q host init sync patch 2>&1 | tee ~/r8q-logs/1-fontes.log
```

```bash
tools/build_rom.sh ~/android-r8q product 2>&1 | tee ~/r8q-logs/2-produto.log
```

```bash
tools/build_rom.sh ~/android-r8q images 2>&1 | tee ~/r8q-logs/3-imagens.log
```

```bash
tools/build_rom.sh ~/android-r8q rom 2>&1 | tee ~/r8q-logs/4-rom.log
```

```bash
tools/build_rom.sh ~/android-r8q check report 2>&1 | tee ~/r8q-logs/5-relatorio.log
```

Para retomar, repita só da etapa que falhou em diante. O Android não recompila o que já está pronto.

Candidato, nas mesmas fontes:

```bash
R8Q_PROFILE=extreme-sustained tools/build_rom.sh ~/android-r8q patch product images rom check report 2>&1 | tee ~/r8q-logs/sustentado.log
```

| Variável | Controla |
|---|---|
| `R8Q_JOBS` | downloads do `repo sync`. Não limita a compilação |
| `R8Q_BUILD_JOBS` | tarefas do Ninja. Se a máquina travar por RAM, comece com RAM ÷ 4 |
| `R8Q_PROFILE` | `reference`, `daily`, `performance`, `extreme-burst`, `extreme-sustained` ou `oc-lab` |
| `R8Q_GROUPS` | grupos além dos do perfil |

Cuidados:

- O `sync` devolve à base os projetos que têm patches daqui. Guarde suas edições antes.
- O manifesto congelado já traz os projetos do r8q. Não copie o manifesto local do kit antigo por cima.
- **Nunca misture** `boot.img`, `dtbo.img` e `vendor_dlkm` de builds diferentes.

### Onde fica cada coisa

| O quê | Onde |
|---|---|
| Imagens e ZIP | `~/android-r8q/out/target/product/r8q`. Os dos outros perfis ficam em `out-<variante>-<perfil>-<id>` |
| Relatório que pode sair da máquina | `~/android-r8q/relatorios/<build>-<variante>-<perfil>/publico` |
| Símbolos e logs, que não podem | a mesma pasta, em `privado` |

### O kernel rápido é igual ao da ROM?

Depois de ter os dois com o **mesmo perfil e o mesmo Clang**:

```bash
tools/compare_builds.py ~/r8q-kernel/out-kernel/<id> ~/android-r8q/out/target/product/r8q/obj/KERNEL_OBJ
```

Com Clang diferente, use o `kernel_report.py`, que mostra a diferença sem reprovar. Esta comparação nunca foi feita: é a primeira coisa que a sua máquina pode provar e a minha não.

## 6. No telefone

Só em aparelho de laboratório, sem dados pessoais: a partição de dados fica sem criptografia. Nada aqui grava no telefone sozinho.

1. Leia [recovery.md](recovery.md) e faça a cópia de segurança.
2. Instale o **controle** e cumpra [o primeiro boot](status.md#primeiro-boot). Sem ele, nenhum candidato diz nada.
3. Siga a [ordem sugerida](RESEARCH-7.4.md#ordem-sugerida-no-aparelho) e as regras de [performance.md](performance.md#como-medir).

## 7. Voltar atrás

| O que mudou | Como volta |
|---|---|
| Ajuste em execução | reinicie. Nenhum fica gravado |
| Série na árvore | `tools/patches.py revert --workspace ~/android-r8q` |
| Kernel de um perfil | reinstale o ZIP do controle, inteiro |
| Não liga | o recovery do controle, e depois [recovery.md](recovery.md) |
| Uma pasta de saída | apague `out`, se for a do último perfil, ou `out-<variante>-<perfil>-<id>`. As outras não dependem dela |

## Se falhar

O primeiro erro costuma ser o que importa. O último é consequência.

```bash
grep -m 5 -nE 'ERRO|FALHA|error:|FAILED:|No rule to make|not our ref|Killed' ~/r8q-logs/4-rom.log
```

```bash
tail -n 40 ~/r8q-logs/4-rom.log
```

No kernel, o script já mostra o erro e diz onde está o log inteiro. `Killed` é falta de RAM: baixe o `R8Q_BUILD_JOBS`.

### O controle liga e o candidato não

Volte ao controle e ache o grupo culpado compilando metade deles por vez. Comece sem o `gpu-acd`, o único que depende de o firmware da GPU aceitar:

```bash
R8Q_GROUPS="sched-bore cpufreq-fast binder-prio" tools/build_rom.sh ~/android-r8q patch product images rom check
```

O que coletar de cada tentativa está em [diagnosis.md](diagnosis.md).

### Commit que sumiu

Se o `sync` terminar em `not a valid SHA1`, o commit costuma ainda estar no servidor, só que fora da branch. Busque pelo SHA e repita a etapa:

```bash
tools/fetch_pinned.py ~/android-r8q
```

Se ele responder `FALHOU`, o commit sumiu mesmo. `build/make`, `build/soong` e `vendor/lineage` já tiveram o histórico reescrito uma vez. Se um SHA sumir, **não troque por outro sem anotar**. Compile a ponta em um workspace novo:

```bash
R8Q_SOURCE=branch tools/build_rom.sh ~/android-r8q-ponta
```

O script avisa o que andou, e o relatório guarda o manifesto usado. Os três projetos andam juntos.

## O que me mandar

| Arquivo | De onde |
|---|---|
| Saída do doctor | `tools/doctor.sh ... 2>&1 \| tee doctor.txt` |
| `identidade.txt`, `relatorio.txt`, `relatorio.json`, `vm.json`, `cpu.json`, `mem.json` | `out-kernel/<id>` e `out-kernel/<id>-vm` |
| A pasta `publico` inteira | `relatorios/<build>-<variante>-<perfil>` |
| `r8q-a.json` e `r8q-a.md` | `tools/soc_map.py` |
| `relatorio.md`, `medidas.csv`, `series.csv` e os `.svg` | `tools/bench_sustained.py report` |
| `resultado.json` | `tools/oc_lab.py` |

Nunca mande `privado/`, `bruto.txt`, número de série, IMEI, EFS, chaves ou a ROM. Use um apelido, como `r8q-a`.
