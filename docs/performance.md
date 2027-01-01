# Desempenho

**Situação em 2026-12-31**: nenhuma medida foi feita no aparelho, então nenhum ganho é afirmado aqui. O que existe são dois pacotes opcionais testados no computador, o script que os mede e uma lista do que a base já faz.

## Perfis

| Perfil | O que tem | Estado |
| --- | --- | --- |
| `reference` | A série `base`, sem nenhum grupo opcional | É o controle de toda comparação |
| `daily` | Hoje, o mesmo que `reference` | Vazio de propósito: só entra o que ganhar uma medida |
| `performance` | `reference` mais `shader-cache` e `power-hints` | Experimento, `não testado` no aparelho |

Os três saem do mesmo código. Para montar o `performance`:

```bash
R8Q_GROUPS="shader-cache power-hints" tools/build_rom.sh ~/r8q
```

Cada opção tem uma chave que não pede outra build. Ela exige root, portanto a build userdebug, menos a do desfoque. O piso da GPU e o `kyber` já vêm ligados na série `base`:

| Opção | Chave | Desligada em |
| --- | --- | --- |
| Cache de shaders | `debug.egl.blobcache.multifile` | `false`, e vale para quem abrir depois |
| Dica ao abrir app | `vendor.powerhal.r8q.launch` | `false` |
| Dica ao tocar na tela | `vendor.powerhal.r8q.interaction` | `false` |
| Dica ao carregar jogo | `vendor.powerhal.r8q.game_loading` | `false` |
| [Piso de carga da GPU](#o-piso-da-gpu) | `/sys/module/governor_adreno_tz/parameters/busy_percent_max` | `100` |
| [Escalonador do disco](#o-disco) | `/sys/block/sda/queue/scheduler` | `mq-deadline`, o padrão do kernel |
| [Desfoque](#o-desfoque), só com o grupo `blur` | `settings put global disable_window_blurs` | `1` |

### O que cada pacote faz

- **`shader-cache`** guarda até 32 MiB de shaders por app, contra 2 MiB, e aceita os maiores que 64 KiB. Precisa das duas correções que vão junto: sem a do `frameworks/native` nada volta do cache, e só com ela 39 de 40 shaders grandes voltaram trocados no teste.
- **`power-hints`** sobe o piso de uso da CPU para o app da frente: 60% por até 3 s ao abrir, 30% por até 1 s ao tocar, 60% por até 5 s ao carregar jogo. Nenhum núcleo fica preso no máximo.

### Volta ao normal

| Quando | O que acontece | Prova |
| --- | --- | --- |
| A carga acaba | A dica é cancelada ou vence, e o piso volta a zero | testado no host, `tests/power_hints/run.sh` |
| O HAL cai | Ao subir de novo, ele zera o piso | testado no host |
| O aparelho esquenta | O teto de temperatura vence. O piso só pede, quem limita é o resfriamento | verificado no código |
| Economia de bateria | O Android não manda a dica de abertura | verificado no código |
| Reinício | Nada fica gravado | verificado no código |

### O que está indisponível, e por quê

| Operação | Motivo |
| --- | --- |
| Desempenho sustentado e fixo | Precisa de frequências que o aparelho aguente por meia hora. Sem a curva de temperatura, qualquer número seria chute |
| Frequência mínima da GPU pedida pelo HAL | A câmera já é dona de `min_freq`. Dois donos desfazem o trabalho um do outro |
| Sessão de tempo de quadro (ADPF) | Nenhum dos dois HALs tem algo útil a fazer com ela no r8q |
| Overclock, undervolt e desligar limite de temperatura | Fora do projeto |

O HAL responde que não tem suporte, e o Android para de pedir. Antes ele dizia que aceitava tudo e não fazia nada.

## O que a base já faz

Repetir isto não é melhoria. As dez primeiras linhas passam na VM com o kernel do fork original também.

| Opção | Valor | Prova |
| --- | --- | --- |
| TCP | BBR | testado no host (QEMU) |
| Fila de rede | FQ | testado no host (QEMU) |
| Escolha de idle da CPU | TEO | testado no host (QEMU) |
| Memória | MGLRU ligado | testado no host (QEMU) |
| Troca em zram | LZ4, 50% da RAM, um dono só | testado no host (QEMU): 8 MiB vão e voltam sem erro |
| `page-cluster` | 0 | testado no host (QEMU) |
| Piso das tarefas de tempo real | 256 de 1024 | testado no host (QEMU) |
| `uclamp` por grupo | ligado | testado no host (QEMU) |
| Escalonador do UFS | `kyber` | testado no host (QEMU): o kernel aceita. Quem escolhe é o init |
| Endereço do roteador na troca de banda do Wi-Fi | guardado | testado no host (QEMU): some ao sair da rede |
| Relógio do kernel | 300 Hz | compilado |
| Governador e EAS | `schedutil`, com capacidade e consumo no DTS | compilado |
| Blur | **Já desligado**: a imagem sai com `supports_background_blur=0`. O grupo `blur` o liga | testado no host (produto avaliado) |
| Desenho da interface | `skiagl` | testado no host (produto avaliado) |
| Bibliotecas nativas arm64 | ThinLTO, com `-O3` na ligação | verificado no código |

No aparelho, confira tudo de uma vez, com root:

```bash
adb shell 'cat /proc/sys/net/ipv4/tcp_congestion_control /proc/sys/net/core/default_qdisc /sys/devices/system/cpu/cpuidle/current_governor /sys/kernel/mm/lru_gen/enabled /sys/block/zram0/comp_algorithm /proc/sys/vm/page-cluster /proc/sys/kernel/sched_util_clamp_min_rt_default /sys/block/sda/queue/scheduler /proc/sys/net/ipv4/conf/all/arp_evict_nocarrier /proc/sys/net/ipv6/conf/all/ndisc_evict_nocarrier; cat /sys/devices/system/cpu/cpufreq/policy*/scaling_governor /sys/class/devfreq/*gpu*/governor'
```

## Commits de desempenho do kernel

Todos estão compilados e todos ficam. A coluna do meio é relato do autor no commit, não prova deste port.

| Commit | O autor relata | O que medir aqui |
| --- | --- | --- |
| `9b31c1fc604e` e `0638e722c4d5`: 60 e 120 Hz sem apagar a tela | Oito trocas no painel EA8079B, menos de 2 ms cada. O S6E3FC3 não foi testado | Tela preta ou piscada na troca, por painel. Consumo rolando e parado |
| `c67732e66205`: GPU volta para `simple_ondemand` se o TrustZone recusar | Nada medido | Qual governador ficou. Só há comparação se os dois existirem |
| `65e8ed332020`: GPU sobe quando passa de 50% de carga | Quadros perdidos na cortina caem de 40 a 47% para 10%, com a tabela antiga da GPU | [O piso da GPU](#o-piso-da-gpu), na cortina e em jogo longo |
| `3b2521c5674a`: GPU dorme após 80 ms | Pausas acima de 66 ms já a faziam dormir | Consumo com a tela parada, contra engasgo ao voltar a rolar |
| `0a30180e080e`: UFS acelera com 25% de carga | Leituras de 4 KiB não chegavam à velocidade cheia | Leitura aleatória em fila curta e consumo em repouso |
| `9128696c4bcc`: sem WriteBooster na `KLUDG4UHDB-B2D1` | A memória anuncia e recusa o recurso | Nada. É correção, não opção |
| `8136035a6e70`: PCIe acorda mais rápido | 625 ms para 85 ms em quatro ciclos | Tempo de retomada, e se modem e Wi-Fi voltam |
| `4b29266d510b`: Wi-Fi se recupera de firmware perdido | Três falhas provocadas | Quantas vezes acontece em 50 ciclos |
| `0eb51f77f8e9`: o SDX55 cumprimenta primeiro | Zero de 9 inícios completos antes, 13 de 13 depois | Rede móvel em dez boots frios |

O [kernel-7.4.md](kernel-7.4.md#tensões-e-frequências) tem mais um candidato: o fork tirou os três pontos mais baixos dos núcleos pequenos, e isso pode custar bateria parada.

## As seis áreas

| Área | O que já dá para testar | O que falta para decidir |
| --- | --- | --- |
| Toque e abertura de apps | `power-hints`, com `measure.py` | Um trace que mostre espera na fila da CPU. Sem ela, a dica só gasta energia |
| GPU, 120 Hz e jogos | `shader-cache` e o [piso da GPU](#o-piso-da-gpu) | Painel, governador em uso e sessões de 30 minutos |
| Memória | Nada pronto. MGLRU e zram já estão ligados | PSI, refaults e mortes pelo LMKD em uso real. Depois, uma variável por vez |
| UFS | `kyber` contra `mq-deadline`, com `measure.py`. [Como medir](#o-disco) | A medida e o consumo. O autor trocou o escalonador sem publicar nenhum dos dois |
| Suspensão e rede | Nada a ligar: são correções | Tempo de retomada, sono profundo e despertares |
| Uso diário da ROM | Nada pronto | Trace da tela inicial, recentes, painel rápido e notificações. Sem trace, não há o que corrigir |

### Jogos param em 60 quadros

O Android 17 limita a 60 quadros todo jogo que não pede uma taxa. Vale para qualquer aparelho e não é defeito do port. Uma comparação a 120 Hz sem mudar isso mede 60 contra 60.

Para medir a 120 Hz, ligue **Desativar o frame rate padrão para jogos** nas opções do desenvolvedor. A escolha se perde quando o telefone reinicia. Confira:

```bash
adb shell getprop debug.graphics.game_default_frame_rate.disabled
```

## Compilação

| Experimento | Resultado | Decisão |
| --- | --- | --- |
| C0, controle | Duas builds limpas do kernel, 284 arquivos. O `Image` difere em 59 bytes, que são três identificadores de build | `compilado`. É a referência |
| C1, ThinLTO no kernel | Compila e passa em 41 verificações na VM. Código 2,2% maior, `Image` 3,5% maior, 960 KiB a menos de margem antes do DTB | **Rejeitado por enquanto** |
| C2, ThinLTO e `-O3` seletivos | O ThinLTO já é o padrão do Soong em arm64, com `-O3` na ligação. O Mesa compila à parte, em `release`, sem LTO | `não testado`. Só vale com um perfil que aponte a biblioteca |
| C3, PGO e AutoFDO | A build do crDroid passa um perfil ao kernel se achar `gki/…/kernel.afdo`. Esta árvore não tem, e `AUTOFDO_CLANG` está desligado | `não testado`. Faltam amostras do r8q |
| C4, ART | SystemUI e launcher já saem compilados com `speed`. Apps instalados usam perfil | `verificado no código`. Nada óbvio a mudar |

**Por que o ThinLTO do kernel ficou de fora.** Com LTO, o kernel não gera as assinaturas de símbolos (`GENDWARFKSYMS`), e sem elas o Rust Binder exige desligar a conferência de módulos (`MODVERSIONS`). Ligar só `KERNEL_LTO=thin` no crDroid desliga o Rust Binder sem avisar. O preço é perder uma proteção de boot em troca de um ganho que ninguém mediu.

**CPU.** A build usa `armv8-2a-dotprod` e `cortex-a76`, e os núcleos pequenos são A55. No clang 22, a lista do A76 só tem dois itens que a do A55 não tem: `crypto`, um nome conjunto para instruções que o A55 também executa, e `ssbs`, que o compilador não gera sozinho.

**Para experimentar o C2**, comece com um perfil real. A ROM não traz o `simpleperf`, então use o do NDK, com root:

```bash
adb push "$ANDROID_NDK/simpleperf/bin/android/arm64/simpleperf" /data/local/tmp/
```

```bash
adb shell /data/local/tmp/simpleperf record -a -g --duration 20 -o /data/local/tmp/perf.data
```

Se o Mesa aparecer no topo, o teste é ligar `b_lto` por `BOARD_MESA3D_MESON_ARGS`, sozinho, e comparar com `tools/bench.py`. Depois, `-O3`, também sozinho.

Compilador, comandos, tamanhos e hashes ficam em `relatorios/<build>/publico` a cada build.

## Como medir

1. Meça primeiro o ruído: rode o mesmo perfil contra ele mesmo. Se a ferramenta aceitar um ganho aqui, o problema é o teste.
2. Deixe o telefone parado por meia hora depois da primeira inicialização, para o ART terminar.
3. Use o mesmo aparelho, brilho fixo, modo avião e bateria entre 40% e 80%, fora do carregador.
4. Rode a comparação. O script alterna a ordem, espera esfriar e descarta rodada com limite térmico:

```bash
tools/measure.py --alias r8q-a --ambient 24 --prop vendor.powerhal.r8q.launch --out medidas.csv
```

```bash
tools/measure.py --alias r8q-a --ambient 24 --prop vendor.powerhal.r8q.interaction --scenario scroll --out medidas.csv
```

5. Decida:

```bash
tools/bench.py medidas.csv --base reference --candidate performance --goal app-start
```

Regras de aceite, escritas no código da ferramenta:

- Pelo menos cinco pares válidos, ou três nas sessões `sustained-*`.
- Ganho de 3% ou mais na métrica escolhida antes, acima do ruído.
- No `daily`, energia por tarefa até +3%. Sem medida de energia, a resposta é **inconclusivo**.
- Outra métrica até −2% e temperatura final até +2 °C.

Nenhum contador de energia do r8q foi conferido contra um medidor. Até alguém fazer isso, nada entra no `daily` por este caminho, só no `performance`.

### O piso da GPU

Desde 31 de dezembro o kernel não deixa a GPU passar de 50% de carga, mesmo que o TrustZone peça menos. Isso ajuda a cortina de notificações e pode atrapalhar um jogo longo, se esquentar mais. [Os números do autor não valem aqui](kernel-7.4.md#o-piso-da-gpu). Meça os dois jeitos:

```bash
tools/measure.py --alias r8q-a --ambient 24 --option gpu-load-limit --scenario shade --out medidas.csv
```

```bash
tools/bench.py medidas.csv --base reference --candidate performance --goal shade
```

No resultado, `performance` é com o piso e `reference` é sem ele. Para jogo, faça as [sessões longas](#sessões-longas) dos dois jeitos. Com root, isto o desliga até reiniciar:

```bash
adb shell 'echo 100 > /sys/module/governor_adreno_tz/parameters/busy_percent_max'
```

### O disco

A árvore do aparelho troca o escalonador do UFS para o `kyber`. O commit não diz por quê nem traz medida. O teste usa um arquivo de 256 MiB, que ele mesmo apaga, e grava alguns GB a cada par:

```bash
tools/measure.py --alias r8q-a --ambient 24 --option io-scheduler --scenario disk --out medidas.csv
```

```bash
tools/bench.py medidas.csv --base reference --candidate performance --goal disk-busy
```

`performance` é o `kyber`. A meta é a leitura de 4 KiB com outra gravação em andamento, que é onde o escalonador decide alguma coisa. A comparação reprova se essa leitura melhorar à custa da gravação.

### O desfoque

A árvore original passou a ligar o desfoque em 31 de dezembro, junto com o piso da GPU. O autor relata 10% de quadros perdidos na cortina com os dois, o mesmo de antes sem nenhum. Falta o número que interessa aqui: o piso sem o desfoque. Por isso o desfoque virou um grupo, desligado por padrão.

No mesmo dia, o crDroid ligou o desfoque também no painel de volume, no menu de energia e na tela de bloqueio. Sem o grupo, essas telas usam cor opaca e não pedem desfoque ao SurfaceFlinger: `verificado no código`. Com o grupo, o custo inclui as três, e o cenário da cortina não as mede.

Para saber quanto ele custa neste aparelho, compile com o grupo e compare. `performance` é com o desfoque:

```bash
R8Q_GROUPS="blur" tools/build_rom.sh ~/r8q
```

```bash
tools/measure.py --alias r8q-a --ambient 24 --option window-blur --scenario shade --out medidas.csv
```

Quem compilar com o grupo pode desligar o desfoque nas opções do desenvolvedor. A economia de bateria também o desliga.

### Sessões longas

Ainda não há script. Faça três sessões de 30 minutos por perfil, guarde a curva inteira e use a média dos 10 minutos finais. Anote à mão uma linha por sessão no mesmo CSV, com cenário `sustained-gpu`, por exemplo. O tempo até o primeiro limite térmico vai em outra linha, como outra métrica.

Mantenha os traces em lugar privado. Eles mostram nomes de apps e horários de uso.

## Rejeitados

| Experimento | Motivo |
| --- | --- |
| ThinLTO no kernel | Desliga a conferência de módulos |
| HAL de energia da CLO | Não tem o SM8250 e pede uma biblioteca fechada |
| `powerhint.json` do LineageOS para o SM8250 | 15 dos 22 nós não existem no 7.4: KGSL, `schedtune`, barramentos da Qualcomm e nós da Samsung. Dos sete que sobram, seis prendem a frequência da CPU |
| `init.qcom.post_boot.sh` | Ajusta o WALT, o `core_ctl` e o `lpm_levels`, que são do kernel 4.19 da Qualcomm |
| Desligar o blur | Já está desligado |
| Cache de shaders só pela propriedade | Sem as correções, piora: nada volta do cache |
| Reduzir a escala das animações | Muda a aparência, não o desempenho |
