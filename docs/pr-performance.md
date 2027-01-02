# r8q: experimentos de desempenho no Linux 7.4

**Rascunho. Os grupos deste PR não rodaram em telefone**, e nenhum ganho é afirmado. O PR traz grupos de patches desligados por padrão, um jeito rápido de compilar e comparar o kernel, e as ferramentas para medir no aparelho.

**O controle ainda não liga o Android.** A ROM compila e o recovery funciona em um SM-G781B, mas o bootloader abre sempre o recovery. O estado e o próximo teste estão em [ESTADO.md](ESTADO.md).

Com `R8Q_PROFILE=reference`, que é o padrão, entram os patches da `main` e as correções achadas no aparelho. Elas ainda não estão na `main`.

## O que muda

- **20 grupos de kernel e um da ROM**, cada um desligado, com origem, motivo, teste e volta em `patches/series.json`. Onze são próprios e dois ligam recursos do 7.4. Os outros vêm do Android, do CachyOS, do autor do BORE ou são reversão do fork, com autoria preservada.
- **Seis perfis**: `reference`, `daily`, `performance`, `extreme-burst`, `extreme-sustained` e `oc-lab`. Cada conjunto compila em pasta própria, com um identificador que muda com patch, revisão e compilador.
- **Só o kernel**: `tools/build_kernel.sh` baixa quatro projetos, não 400 GB.
- **Medição refeita**: uma métrica principal, direção por métrica, ruído A/A, censura, todos os pares na conta e sessões de trinta minutos com a curva inteira.
- **Relógio real da GPU**, pelo contador de ciclos. O `cur_freq` só repete o pedido.

## O que a VM mostrou

Política de escalonador e memória, em uma CPU simulada. **Não é desempenho de telefone.**

| Grupo | Resultado | Perfil |
|---|---|---|
| `cpu-shares`, próprio, no `init` | interface que divide o núcleo com trabalho de fundo: 11,9 → 0% de quadros atrasados. Sozinho abre uma travada: a maior espera por um mutex do kernel vai de 12 a 203 ms | pico e sessão longa, só com o de baixo |
| `sched-proxy`, recurso do 7.4 que o Google liga no Android 18 | quem espera um mutex empresta a CPU ao dono. A espera de 203 ms cai para 14 | pico e sessão longa |
| `sched-bore` | quadros de jogo atrasados contra uma thread do próprio app: 79 → 5%. Contra outro grupo do Android, **não ajuda**. O trabalho longo cai de 28 para 11% da CPU | pico e sessão longa |
| `cpu-rampup`, próprio | até a frequência máxima: 122 → 29 ms. Relógio em carga leve: +27% | pico |
| `binder-prio`, do Android com correções | interface que chama um serviço num núcleo disputado: 21,6 → 0,4% de quadros atrasados. O 4.19 tinha isso, e o 7.4 não | pico e sessão longa |
| `rust-inline`, recurso do 7.4 com a regra corrigida | cada chamada do Binder gasta 6,5% menos instruções, com os compiladores da ROM | pico e sessão longa |
| `cpufreq-fast`, próprio | três threads de tempo real a menos. Mesma latência | pico e sessão longa |
| `thinlto`, próprio | 17.024 símbolos com o mesmo CRC, com Rust, Binder e CFI. Folga de boot: 4,1 → 3,0 MB. Ganho: nenhum medido | fora |
| `sched-hz1000` | piora o jogo disputado | recusado |
| `sched-pelt` | o toque melhora e a rolagem perde quadros | recusado |

O resto está em [RESEARCH-7.4.md](RESEARCH-7.4.md).

**900 MHz na GPU: bloqueado.** Ninguém publicou a tensão. O laboratório para em 670 MHz, e só em chips de 587. Veja [OC-R8Q.md](OC-R8Q.md).

## Riscos

- **`mglru-fg`** mexe em 22 arquivos do gerenciador de memória. Passou com KASAN e toda página conferida, mas é o grupo que mais pode corromper dados.
- **`gpu-acd`**: o firmware da GPU pode recusar, e aí a tela não inicia. Tenha a imagem anterior pronta.
- **`sched-bore`** tira tempo do trabalho longo: câmera gravando com jogo aberto é o caso a vigiar.
- **`gpu-turbo`** e **`afdo-collect`** são de laboratório e não entram em perfil de uso.
- O controle compilou e chegou ao recovery em um aparelho, mas o Android ainda não iniciou. Sem isso, nenhum candidato diz nada.

## Como repetir

```bash
git clone --branch perf/7.4-integration https://github.com/bonecopreparado/crdroid-mainline-clo ~/r8q && cd ~/r8q
```

```bash
python3 tests/run.py
```

```bash
tools/get_toolchain.sh ~/r8q-llvm && R8Q_LLVM=~/r8q-llvm tools/build_kernel.sh ~/r8q-kernel
```

```bash
R8Q_LLVM=~/r8q-llvm R8Q_PROFILE=extreme-burst tools/build_kernel.sh ~/r8q-kernel patch config build test report vm
```

O guia inteiro, com a ROM, é o [COMPILAR-NA-MINHA-MAQUINA.md](COMPILAR-NA-MINHA-MAQUINA.md).

## Conferido

| O quê | Resultado |
|---|---|
| Testes sem rede | 279 testes, nenhuma falha |
| Cada grupo sozinho, no kernel completo | aplica, compila sem aviso, 99 verificações na VM. Exceções: `cpu-low-opps` só muda o DTB, `afdo-collect` só teve configuração e objetos conferidos, e `rust-inline` só rodou com a série inteira |
| Tudo junto | 41 combinações sem conflito, 99 verificações |
| Tudo junto com KASAN, lockdep e kmemleak | 99 verificações do boot, 39 da CPU e 9 da memória. Nenhum relatório além dos provocados |
| Busca de função com tipo errado (CFI) nos 33 arquivos C mudados que o aparelho compila | nenhuma |
| Clippy nos arquivos Rust mudados | nenhum aviso |
| Build só do kernel, do zero, com o LLVM fixo | sem aviso, 9 min 10 s em 4 vCPU. `Image`, DTB e 17.024 CRCs iguais aos do build da pesquisa |
| DTB contra o esquema, só os avisos novos | nenhum |
| `extreme-sustained` contra o controle, os dois com o `clang-r584948` | nenhum aviso. `Image` 66 KiB maior, `.text` 12 KiB maior, folga de boot 64 KiB menor: 4,03 MB. Medido antes de o `rust-inline` entrar no perfil |
| Produto com os grupos novos, makefiles reais | 62 conferências, nenhuma falha |
| Clang da ROM, `clang-r596125` e Rust 1.93.1 | o controle compila sem aviso, com a `Image` do mesmo tamanho, e passa na VM em 99 verificações do boot, 26 da CPU e 14 da memória. O `extreme-burst`, já com o `rust-inline`, passa em 99, 45 e 14. O `extreme-sustained` e o ThinLTO não foram refeitos com ele |
| Clang padrão do Soong, `clang-r584948`, que o crDroid troca | o controle compila sem aviso, com a `Image` do mesmo tamanho e os 16.261 símbolos de C com o mesmo CRC. O `extreme-burst` passa em 99 verificações do boot, 45 da CPU e 14 da memória na VM. Todos os grupos com ThinLTO compilam sem aviso e deixam 2,98 MB de folga de boot. Os dois últimos foram medidos, um sem e outro com o `rust-inline` |
| Nomes e dependências dos módulos do port contra os 1.283 projetos da ROM | nenhum repetido, nenhum faltando |
| Núcleos saindo e voltando com doze threads em dois mutex | ninguém parado, também com KASAN e lockdep |
| `rust-inline` com KASAN e lockdep | 99 verificações do boot e 31 da CPU e do Binder, sem relatório novo. A parte de memória não rodou com ele |

## Falta

A primeira evidência física que falta é **o controle iniciar em um r8q**. Depois, a classe da GPU da unidade e um par A/A de trinta minutos. A matriz pendente está em [performance.md](performance.md#medições).

## De onde vem a `main`

A `main` é o PR 2, `r8q-7.4-update-20261231` em `989b1461`, sem os links privados de sessão que estavam nas mensagens de commit e no cabeçalho de 33 patches. O conteúdo dos diffs é o mesmo, mas os SHAs mudaram. O de-para está em [publication-map.csv](../research/publication-map.csv). As branches `r8q-7.4-bringup` e `r8q-7.4-update-20261231` guardam as duas pontas do pacote anterior. Eram para ser tags, mas o acesso desta sessão só envia branches. O primeiro commit da `main`, criado pelo GitHub, foi mantido, e um merge junta os dois históricos sem mudar arquivo nenhum.
