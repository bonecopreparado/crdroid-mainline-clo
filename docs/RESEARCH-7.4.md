# Pesquisa de desempenho no Linux 7.4 para o r8q

**Situação em 2027-01-01**

Nada aqui foi medido em telefone. Os números vêm de uma máquina virtual que monta a CPU do Snapdragon 865 e conta instruções. Eles servem para comparar a **política** de dois kernels. Não valem como FPS, tempo nem consumo.

## O que entrou e o que caiu

| Grupo | O que é | Decisão | Motivo |
|---|---|---|---|
| `cpu-shares` | próprio, no `init` da ROM | candidato a pico e a sessão longa, **só com o `sched-proxy`** | trabalho de fundo fica com 5% de um núcleo ocupado. A interface que divide o núcleo com ele deixa de atrasar. Sozinho, abre [uma travada de 200 ms](#quem-está-com-o-mutex) |
| `sched-proxy` | recurso do 7.4, desligado de origem. O Google liga no Android 18 | candidato a pico e a sessão longa | quem espera um mutex do kernel empresta a CPU ao dono. A maior espera cai de 203 para 14 ms |
| `sched-bore` | BORE 7.0.6 do autor | candidato a pico e a sessão longa | contra uma thread ocupada **do próprio app**, quadros de jogo atrasados caem de 79 para 5%. Contra outro grupo, não ajuda |
| `cpu-rampup` | próprio | candidato a pico | a CPU ocupada chega ao topo em 29 ms, não em 122 |
| `binder-prio` | do Android, com correções próprias | candidato a pico e a sessão longa | o serviço chamado pela interface deixa de disputar como qualquer um: quadros atrasados caem de 21,6 para 0,4% |
| `rust-inline` | recurso do 7.4, com a regra do Kconfig corrigida | candidato a pico e a sessão longa | uma chamada do Binder gasta 6,5% menos instruções |
| `cpufreq-fast` | próprio | candidato a pico e a sessão longa | tira três threads de tempo real do caminho. Não muda latência |
| `zram-lz4` | 17 patches do CachyOS | **fora dos perfis** | o custo por página não muda, e a espera de quem lê cai 4 a 10% |
| `mglru-fg` | 22 patches do CachyOS | **em observação** | mexe em 22 arquivos da memória e não mostrou ganho em oito sequências de apps |
| `gpu-fuse4` | próprio, uma linha | candidato | um chip com fusível 4 sobe de 587 para 670 MHz |
| `gpu-acd` | DTS próprio, valores da Samsung | candidato a sessão longa | o port deixa desligado um recurso que a Samsung liga |
| `gpu-bandwidth` | próprio | candidato a sessão longa | GPU segurada pelo calor fica com a banda menor |
| `gpu-turbo` | próprio | só laboratório | [OC-R8Q.md](OC-R8Q.md) |
| `thinlto` | próprio | **fora dos perfis** | funciona, e ninguém mediu ganho. [THINLTO.md](THINLTO.md) |
| `sched-balance` | par do CachyOS | **fora dos perfis** | nenhuma diferença nas cenas de telefone |
| `sched-slice` | CachyOS | **fora dos perfis** | 59% menos instruções em uma chamada que não se sabe se é frequente |
| `mm-prefetch` | CachyOS | **fora dos perfis** | a VM não tem cache. Só o aparelho responde |
| `cpu-low-opps` | reversão do fork | **fora dos perfis** | pelo perfil de consumo do LineageOS, rodar mais devagar gasta mais por trabalho. Só o aparelho confirma |
| `sched-hz1000` | tick de 1000 Hz | **recusado** | piora o jogo disputado, com e sem BORE |
| `sched-pelt` | próprio, ideia do Android | **recusado** | o toque melhora e a rolagem perde quadros |
| BORE 7.0.4 do CachyOS | - | **recusado** | não aplica em `kernel/sched/fair.c:80` |

"Candidato" quer dizer que vale gastar uma sessão de telefone com ele. Nenhum é vencedor.

## Como ler os números da VM

O QEMU não tem cpufreq nem núcleos de tamanhos diferentes. O [run_cpu.py](../tests/vm/run_cpu.py) monta os oito núcleos com as capacidades e as tabelas do DTB do r8q. Os drivers de verdade, `qcom-cpufreq-hw` e `osm-l3`, escrevem em registradores que ficam na RAM da VM. Com isso o schedutil, o modelo de energia e o EAS funcionam.

- O relógio conta instruções. A mesma build dá o mesmo número.
- Uma instrução custa o mesmo em todo núcleo. Por isso a VM não diz quanto um A77 é mais rápido que um A55.
- Cache, DDR, calor e consumo não existem.
- O sistema é caótico: uma diferença pequena muda a fase dos eventos. Uma rodada só engana. Aconteceu aqui duas vezes. A troca rápida de frequência pareceu 8 ms mais lenta em um tiro único, e a diferença sumiu com oito repetições. O mesmo kernel deu 14 e 29% de quadros atrasados na cena do Binder. Por isso as cenas têm 18 rodadas.
- Os números de cada grupo estão em [results/vm.json](../research/results/vm.json), e a configuração resolvida do controle em [reference.config](../research/results/reference.config).

## Fontes

| Fonte | Revisão | Para quê |
|---|---|---|
| [Linux v7.4](https://github.com/torvalds/linux/tree/87b69755cfd30f028f8f8822a7f1ea88036f7d88) | `87b69755cfd3` | comparação |
| [Vanadium sm8250](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/tree/a7ffdddc4caa1807386d6582ad9260d5d7a9231f) | `a7ffdddc4caa` | base da série |
| [CachyOS/linux](https://github.com/CachyOS/linux) | commits em [PORTS.md](../research/PORTS.md) | escalonador, zram, MGLRU-FG |
| [CachyOS/kernel-patches](https://github.com/CachyOS/kernel-patches/tree/cd5ed777eacadaf8b95e5ca8ed8881aba0453080/7.4) | `cd5ed777eaca` | BORE adaptado |
| [firelzrd/bore-scheduler](https://github.com/firelzrd/bore-scheduler/tree/09d41733c49af7eaa1709e4cff32166b8097af29) | `09d41733c49a` | BORE do autor |
| [notkernel-oss 4.19](https://github.com/notkernel-oss/not_samsung.sm8250-4.19/tree/c95764ec094ec0b54b0202cb457a984e63f8febc) | `c95764ec094e` | comunidade, KGSL |
| [LineageOS sm8250 4.19](https://github.com/LineageOS/android_kernel_samsung_sm8250) | `lineage-23` | tabelas da Samsung |
| [ROCKNIX](https://github.com/ROCKNIX/distribution/tree/434bb0281d03eecbca42fcb17e7d8da65f0d2fbe) | `434bb0281d03` | SM8250 com driver mainline |
| [Android Common Kernel](https://github.com/aosp-mirror/kernel_common), pelo espelho do GitHub | 6.1 a `android-mainline` | Binder, PELT, ThinLTO |
| [Android Common Kernel](https://android.googlesource.com/kernel/common/+/af63e347589d2845d9db5a2775388cdc966b2a12), do Google | `android18-7.3`, `af63e347589d` | Binder, procuração e o que mais ele liga |
| [crDroid system/core](https://github.com/crdroidandroid/android_system_core/tree/0fdeb7fa0751da34ba766671bb653d99c282bc65) | `0fdeb7fa0751` | grupos de CPU do Android 17 |
| [Pixel 6](https://github.com/LineageOS/android_device_google_gs101/tree/04140bb2f4cf908f47327d7fbb596876398f72bf) | `04140bb2f4cf` | peso dos grupos de CPU |

Somas de verificação e endereços completos estão em [perf-sources.json](../research/perf-sources.json).

O kernel da Vanadium andou 48 commits depois da base, até `126806263fc5`. São bateria, carregador, NFC, Wi-Fi, Bluetooth, modem e a matriz de cor da tela. Nenhum toca escalonador, Binder, memória, GPU, cpufreq ou interconexão, então a base do pedido continua.

### Testes de aplicação, refeitos no kernel completo

| Candidato | Resultado |
|---|---|
| `bore-cachy.patch`, SHA-256 `6c9002da…` | **falha** em `kernel/sched/fair.c:80`, como no pedido: o trecho espera blocos `CONFIG_CACHY` |
| `bore-vanilla.patch`, SHA-256 `e7d5730a…` | passa nos 14 arquivos, com cinco linhas de deslocamento em um trecho |
| o par, e o BORE depois do par | passam |
| `f2b79b8927`, `c55440da2f`, os 17 do zram, os 22 do MGLRU-FG | passam, em ordem |
| os dois do `binder-prio` | passam |
| 41 combinações: cada grupo só, pares que dividem arquivo, todos, todos menos um | nenhum conflito |

Nenhum par de grupos é incompatível. `gpu-turbo` exige `gpu-acd`.

## Mapa dos drivers

| Domínio | Arquivo e função | Quem decide | Unidade | Contador confiável |
|---|---|---|---|---|
| CPU | `drivers/cpufreq/qcom-cpufreq-hw.c`: `qcom_cpufreq_hw_read_lut()`, `..._target_index()` | schedutil escolhe, EPSS executa | MHz | `DOMAIN_STATE` em `cpuinfo_cur_freq`, e ciclos no `mem_probe` |
| Limite por calor da CPU | `qcom_lmh_dcvs_notify()` | LMh, no hardware | MHz | o mesmo `DOMAIN_STATE` |
| L3 | `drivers/interconnect/qcom/osm-l3.c`: `qcom_osm_l3_set()` | maior pedido entre os núcleos, pela tabela do DTS | índice, vindo de kB/s | nenhum. Só latência |
| CPU para LLCC | `drivers/soc/qcom/icc-bwmon.c`, `cpu-bwmon` | o monitor mede por 4 ms e escolhe um ponto | kB/s | o evento `qcom_bwmon_update` |
| LLCC para DDR | o mesmo, `llcc-bwmon` | idem | kB/s | idem |
| DDR | `drivers/interconnect/qcom/bcm-voter.c`, BCMs `MC0` e `ACV` | RPMh, no maior pedido de todos os processadores | kB/s no pedido, MHz na RAM | nenhum no kernel. Só latência |
| GPU | `msm_gpu_devfreq.c`, `governor_adreno_tz.c`, `a6xx_gmu.c` | TrustZone escolhe, GMU executa | MHz | `PERF_CP_ALWAYS_COUNT`, em `gpu_real` |
| GPU para DDR | ICC, em `opp-peak-kBps` | o ponto da GPU | kB/s | `interconnect_summary` |
| UFS | `drivers/ufs`, devfreq próprio | carga acima de 25% | marcha | `clk_summary` |

Hz, kB/s e índice são coisas diferentes. Um pedido de banda não prova que a RAM mudou.

O [soc_map.py](../tools/soc_map.py) preenche esta tabela com o que o seu aparelho responde. Ele lê uma lista fechada e nunca percorre o debugfs.

## Escalonador

### O domínio real

O kernel monta **um domínio só** para os oito núcleos, com um núcleo por grupo: 128 grupos vistos, 128 com uma CPU. As capacidades são 284, 871 e 1024, e o EAS fica ligado.

Isso decide o par do CachyOS. O segundo patch compara grupos com números diferentes de núcleos, e aqui eles nunca diferem. O "4+3+1" da ficha técnica não aparece no escalonador.

### A, B, C e D em 300 Hz, e o fatorial com 1000 Hz

Uma CPU Prime disputada. "Atrasado" é o quadro que passa do prazo.

| Medida | A: EEVDF | B: par | C: BORE | D: BORE e par | EEVDF, 1000 Hz | BORE, 1000 Hz |
|---|---:|---:|---:|---:|---:|---:|
| Interface a 120 Hz, prioridades do Android, atrasados | 3,1% | 3,1% | 0% | 0% | 0% | 0% |
| A mesma, P99 | 9,0 ms | 9,0 | 7,4 | 7,4 | 7,0 | 7,1 |
| Interface sem prioridade, atrasados | 34% | 37% | 2,5% | 2,5% | **52%** | 5,0% |
| Jogo a 60 Hz contra uma tarefa ocupada, atrasados | 79% | 75% | **5%** | 5% | **100%** | 26% |
| Tarefa longa contra quatro curtas, parte da CPU | 27,8% | 27,7% | **11,3%** | 11,3% | 27,2% | 14,6% |
| Fatia pedida | 2,8 ms | 2,8 | 3,33 | 3,33 | 2,8 | 2,0 |
| Fatia medida, duas tarefas iguais | 3,3 ms | 3,3 | 6,6 | 6,5 | 3,0 | 3,0 |

- O BORE ajuda onde há disputa **dentro do mesmo grupo de CPU**. Na próxima seção ele perde quase todo o efeito.
- **A conta é paga pelo trabalho longo**, que cai a menos da metade. Câmera gravando com jogo aberto, download e instalação são os casos a vigiar.
- A fatia de 2 ms do BORE vira 3,33 ms em 300 Hz, como o pedido previa. Na prática a troca leva dois ticks, 6,6 ms.
- 1000 Hz perde. Dá mais pontos de troca a quem compete com o jogo, e custa 700 interrupções por segundo em cada núcleo ocupado.
- `kernel.sched_bore=0` não devolve o EEVDF: a fatia maior continua. O controle tem que ser outra build.
- B é igual a A. A diferença de 79 para 75% está dentro do que muda entre rodadas.

Uma thread de áudio em tempo real não perde nenhum de 300 períodos de 5 ms com a interface e três tarefas no mesmo núcleo. Um lock com herança que está com uma tarefa de `nice 19` chega em menos de 2 ms a quem é de tempo real. Fork e exec mantêm a prioridade. Falta o que só o telefone mostra: câmera gravando com um jogo aberto.

### `f2b79b8927`: a chamada repetida

`sched_setparam` com os mesmos valores cai de 3256 para 1335 instruções. Testei fatia própria, volta ao padrão, piso pedido pela tarefa e piso de tempo real que some ao sair: tudo igual ao controle. Só vale promover se um trace mostrar o Android repetindo essa chamada muitas vezes por segundo.

### Os grupos do Android mudam a conta

A tabela acima põe todas as threads no mesmo grupo. No telefone não é assim: o Android põe o app da tela em `top-app`, o resto em `foreground`, `system`, `background` e outros. O kernel divide a CPU ocupada primeiro entre os grupos, e só depois entre as threads. Os dois resultados abaixo são de 18 rodadas:

| Cena, com a thread ocupada em outro grupo | EEVDF | BORE | EEVDF e fundo em 5% | BORE e fundo em 5% |
|---|---:|---:|---:|---:|
| Interface a 120 Hz com `nice -10`, atrasados | 11,9% | 17,4% | **0%** | 0,5% |
| Jogo a 60 Hz, atrasados | 99,7% | 98,5% | **0,6%** | 3,8% |

- **Nem o `nice` nem o BORE valem contra outro grupo.** O ganho do BORE é só contra threads do próprio app.
- Nesta versão do Android os grupos nascem todos com peso 1024, e a árvore do r8q não muda isso. O [Pixel 6](https://github.com/LineageOS/android_device_google_gs101/blob/04140bb2f4cf908f47327d7fbb596876398f72bf/conf/init.gs101.rc#L821-L831) dá 5% ao fundo.
- O `cpu-shares` faz o mesmo com três linhas no `init`, sem tocar no kernel. O Pixel sobe o peso dos outros grupos, o que também deixa as threads do kernel para trás. Aqui só o fundo desce.
- No r8q o fundo só roda nos quatro núcleos pequenos, pelo `cpuset`. É lá que a interface leve e as trocas de app acontecem. Nos núcleos grandes o jogo disputa com `foreground` e `system`, que continuam com o mesmo peso, e ali nada aqui ajuda.
- Dá para medir sem outra build, com `tools/measure.py --option cpu-shares`. Sem o `sched-proxy`, olhe também o pior quadro: o risco está na próxima seção, não na média.

### Quem está com o mutex

O 5% do `cpu-shares` tem um lado ruim que só achei no fim. Se uma tarefa de fundo perde a CPU **com um mutex do kernel na mão**, todo mundo que quer esse mutex espera a próxima vez dela. Com 5% a vez demora.

O 7.4 tem a resposta, desligada: `CONFIG_SCHED_PROXY_EXEC`. O escalonador roda o dono do mutex no tempo de quem espera, com a prioridade **e o grupo** dele. É diferente do `nice` herdado no Binder, que não passa de um grupo para outro. O Google liga essa opção no [`gki_defconfig` da `android18-7.3`](https://android.googlesource.com/kernel/common/+/af63e347589d2845d9db5a2775388cdc966b2a12/arch/arm64/configs/gki_defconfig).

A cena foi feita para provocar: interface a 120 Hz que pede um mutex por quadro, e uma tarefa de fundo que passa 40% do tempo com ele em um núcleo disputado. São 18 rodadas, 1080 quadros, com BORE e a mesma build:

| Medida | Pesos iguais | Pesos iguais, `sched-proxy` | Fundo em 5% | Fundo em 5%, `sched-proxy` |
|---|---:|---:|---:|---:|
| Quadros atrasados | 9,2% | 3,3% | 4,3% | **1,9%** |
| P99 do quadro | 11,7 ms | 10,7 ms | 137 ms | **11,2 ms** |
| Maior espera pelo mutex | 12,0 ms | 7,0 ms | **203 ms** | **13,5 ms** |

- Não é coisa do BORE. Com o EEVDF e o fundo em 5%, a maior espera cai de 80 para 5,7 ms, e os atrasados de 6,9 para 0,4%.
- Por isso o `cpu-shares` agora exige o `sched-proxy`, e os dois entram juntos nos perfis.
- Não vale para trava de leitura e escrita, como a da memória de um processo, nem para dono que dorme esperando disco.
- No Android 17 só processos inteiros mudam de grupo. As threads do app da frente ficam todas no dele, então o risco é entre processos.
- Quem espera continua na fila do processador, e toda suspensão do telefone desliga sete núcleos. Por isso há um teste só para isso: doze threads disputam dois mutex, duas em tempo real, enquanto os núcleos saem e voltam e a prioridade e o grupo de quem espera mudam. Em 28 saídas ninguém se perdeu, também com KASAN e lockdep.
- Não achei cena que piorasse. `sched_proxy_exec=0` na cmdline desliga.

Antes de comparar no telefone, veja se isso acontece nele. Conta as esperas por mutex de cada thread em dez segundos de uso, com root:

```bash
adb shell 'cd /sys/kernel/tracing && echo "flags & 32" > events/lock/contention_begin/filter && echo 1 > events/lock/contention_begin/enable && sleep 10; echo 0 > events/lock/contention_begin/enable; grep contention_begin trace | sed "s/ *\[.*//" | sort | uniq -c | sort -rn | head -n 20'
```

Se a thread do app, a `RenderThread` ou o `surfaceflinger` não aparecerem, este grupo não tem o que ganhar no seu uso.

### O que avaliei e não virou patch

| Assunto | O que achei |
|---|---|
| Interrupções | **Merece medida no aparelho.** O 4.19 de fábrica espalha as interrupções com o `msm_irqbalance`. Aqui ninguém faz isso, e o [`irq-gic-v3.c`](https://github.com/torvalds/linux/blob/87b69755cfd30f028f8f8822a7f1ea88036f7d88/drivers/irqchip/irq-gic-v3.c) manda cada uma ao primeiro núcleo ligado, o 0, que é pequeno. UFS, GPU, tela e Wi-Fi disputam o mesmo núcleo. O `soc_map.py` mostra a divisão |
| Preempção `lazy` | **Vale medir, sem outra build**: `measure.py --option preempt`. Em 18 rodadas ela ajuda a interface que chama um serviço, de 21,6 para 5,7% de atraso, ou de 2,5 para 0% com BORE, e a que divide o núcleo com processos que nascem e morrem. O jogo não muda. Com BORE e os grupos do Android a interface piora, de 17 para 22% |
| Espera por disco | O `iowait_boost` do schedutil já vem ligado |
| Custo de migração | 0,5 ms, o padrão. Nenhuma cena mostrou migração demais |
| Volta do descanso | O port usa o `teo`. A VM não tem estados de descanso, então só o aparelho responde |
| `SCHED_AUTOGROUP` | Ligado, sem efeito: os serviços do `init` não abrem sessão própria |

Para testar as interrupções sem outra build, com shell root, ache o número e mude o núcleo. Um reinício desfaz:

```bash
adb shell 'grep -E "CPU0|ufshcd|gpu-irq" /proc/interrupts'
```

```bash
adb shell 'echo 4 > /proc/irq/<número>/smp_affinity_list'
```

## Quem espera por quem: o Binder

No Android, quem atende uma chamada roda com a prioridade de quem chamou. O driver em C do Android faz isso há anos, e o 4.19 de fábrica também. O 7.4 só tem o Binder em Rust, e **nele essa parte não existe**. O app da frente roda com `nice -10`, o serviço que ele chama com 0, e o quadro espera um serviço que disputa a CPU com todo o resto.

O `binder-prio` traz o código de Alice Ryhl, do kernel do Android 16. Comparei esse código com o driver em C e achei seis diferenças. O segundo patch corrige todas:

| No código do Google | O que acontecia | Na `android18-7.3` de 28/12 |
|---|---|---|
| A prioridade a devolver vinha da thread principal do processo | depois de responder, a thread ficava com a prioridade errada até o próximo descanso | corrigido |
| O piso de um serviço era lido sem sinal | um piso negativo, como o de áudio, era ignorado | **continua** |
| O piso era comparado com quem chama, não com o que o serviço herda | chamada de tempo real caía em `nice 0`, abaixo do piso | corrigido |
| Chamada sem espera usava o padrão de quem manda | o certo é o de quem recebe | corrigido |
| A thread se dizia livre antes de voltar ao normal | 7 de 40.000 chamadas seguidas perdiam a prioridade | corrigido |
| Chamada de volta só mudava a prioridade depois de a thread acordar | quem é urgente esperava uma thread ainda lenta | **continua** |

A última coluna é a ponta [`af63e347589d`](https://android.googlesource.com/kernel/common/+/af63e347589d2845d9db5a2775388cdc966b2a12/drivers/android/binder/), que só li depois de o patch estar pronto. O Google chegou sozinho às mesmas quatro correções. Na `android-mainline` de 29/12 a herança nem existe.

O mesmo teste reprova a versão do Google em dez pontos e aprova a corrigida em todos.

| Medida | Controle | `binder-prio` |
|---|---:|---:|
| Interface a 120 Hz que chama um serviço de 1 ms por quadro, com o núcleo dele disputado: atrasados em 18 rodadas | 21,6% | **0,4%** |
| A mesma, da melhor à pior rodada | 10 a 32% | 0 a 1,7% |
| A mesma, P99 | 10,7 ms | 6,9 ms |
| Custo de uma chamada, prioridades iguais | 45,8 µs | 46,4 µs |
| Custo de uma chamada, prioridades diferentes | 45,7 µs | 49,8 µs |

Aqui todas as threads estão no mesmo grupo. A herança muda o `nice`, não o grupo: se o serviço estiver em outro, vale o peso do grupo dele.

Isto não é otimização nova: é trazer de volta o que o telefone já tinha no 4.19. Por isso é o primeiro grupo que eu testaria para o uso diário. No aparelho, o evento `rust_binder/binder_set_priority` do ftrace mostra cada troca.

### O custo de cada chamada

O Binder em Rust chama funções pequenas de C por fora, como as de trava. O `RUST_INLINE_HELPERS` as embute, e o Google o liga na `android18-7.3`. Com o Clang e o Rust da ROM, na série inteira:

| Instruções por chamada | Sem | `rust-inline` |
|---|---:|---:|
| Mesma prioridade | 47.031 | **43.992** |
| Prioridades diferentes | 50.540 | **47.506** |

O Kconfig recusava, porque pede o mesmo LLVM no Clang e no rustc, e a ROM tem 22 e 21. Só o Clang lê o bitcode, e o LLVM lê o de versões mais velhas, então o patch `0068` pede apenas que o Clang não seja mais velho. A regra original erra também para o outro lado: aceita 21.0 com 21.1.8, que não compila.

## Frequência da CPU

### O gargalo encontrado

O schedutil usa a média do PELT, que esquece pela metade a cada 32 ms. Uma CPU parada que recebe trabalho sem pausa leva **122 ms** para chegar ao topo. São 15 quadros a 120 Hz.

O caso ruim é a rolagem. Duas threads somam 5 ms por quadro no topo. Em um núcleo a 30% da velocidade isso leva 17 ms. As duas dormem até o próximo vsync, a CPU parece dois terços ocupada, e isso é menos que os 80% que fariam a frequência subir. Ela fica lá.

### O que tentei

| Ajuste | Até o topo | 12 ms de trabalho depois de parado | Maior rolagem sem atraso | Relógio médio em carga leve |
|---|---:|---:|---:|---:|
| Padrão | 122 ms | 40,8 ms | 5,0 ms por quadro | 1075 MHz |
| Rampa de 32 ms | 40,6 | 26,0 | 5,0 | 1251 |
| **Rampa de 16 ms** | **29** | **21,6** | **5,5** | **1368** |
| Rampa de 8 ms | 18,0 | 18,0 | 5,5 | 1614 |
| Piso de 30% por `uclamp` | igual | 32,1 | 6,5 | 1075 |
| Piso de 60% | igual | 19,9 | 6,5 | 1747 |
| Rampa de 16 ms e piso de 30% | 29 | 19,6 | **7,0** | 1369 |
| PELT de 16 ms | - | 25 | **4,5 → 3,5** | - |

O PELT curto parece a solução óbvia, e foi o primeiro que fiz. Ele reage rápido a uma tarefa só e **esquece a thread da interface enquanto a de desenho roda**. O par fica subestimado, e a rolagem piora. Está na série para quem quiser repetir.

A rampa olha outra coisa: há quanto tempo a CPU não para. Enquanto ela não parar, a distância até o topo cai pela metade a cada período. A primeira pausa zera tudo. Limites de `uclamp` e de calor continuam valendo.

O custo é real: 27% mais relógio em carga leve. Por isso ela está no perfil de pico e fora do de sessão longa.

A combinação da última linha já existe no aparelho: o grupo `power-hints` pede o piso de 30% ao tocar na tela.

### Troca de frequência sem thread

O driver sabe trocar a frequência na hora, mas o v7.4 desliga isso quando o DTS traz uma tabela de banda, e o do SM8250 traz. Pedir banda de DDR e de L3 dorme, então cada troca acorda uma thread de tempo real. O `cpufreq-fast` troca a frequência na hora e deixa só o pedido de banda para depois.

| Medida | Controle | `cpufreq-fast` |
|---|---:|---:|
| Threads `sugov` | 3 | 0 |
| Tempo de thread por troca | 5,5 µs | menos de 0,01 µs |
| Votos de DDR e L3 para o mesmo trabalho | 3485 | 2414 |
| Até o topo, mediana de oito | 122 ms | 123 ms |
| Votos no fim iguais à tabela do DTB | sim | sim |

O ganho é de menos preempção, não de rapidez.

### Os três pontos baixos dos núcleos pequenos

O commit [`b26f214fa0`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/b26f214fa0acd1960b24a5ee7dfbacfe5a6ba9ad) do fork tirou 300, 403 e 518 MHz, sem explicar. O grupo `cpu-low-opps` devolve.

O perfil de consumo que o LineageOS usa neste aparelho sugere que eles não compensam: 300 MHz gasta 93% da corrente de 614 MHz e faz metade do trabalho. Terminar logo e dormir sai mais barato.

Há também um motivo para isso não mudar nada: `em_create_perf_table()` marca como ineficiente todo ponto que custa o mesmo por instrução que um mais rápido. É o que acontece quando a tensão é igual. O schedutil pula esses pontos. Só o aparelho sabe a tensão:

```bash
adb shell 'for p in 300000 403200 518400 614400; do echo "$p $(cat /sys/kernel/debug/energy_model/cpu0/ps:$p/inefficient)"; done'
```

Se aparecer 1, o experimento acaba aí.

## Memória e barramentos

Overclock de L3, LLCC e DDR não existe pelo kernel: [OC-R8Q.md](OC-R8Q.md#limites-por-domínio). O que dá para mudar é **quando** o ponto certo é pedido.

### O que o 4.19 tem e o 7.4 não

O kernel da Qualcomm usa o `memlat`: contadores da CPU detectam trabalho que espera por memória e sobem L3, LLCC e DDR por isso, mesmo com pouca banda. O 7.4 só olha duas coisas: a frequência da CPU, por uma tabela fixa, e a banda medida pelo BWMON.

Um jogo que persegue ponteiros consome pouca banda e espera muito. Com a CPU em frequência média, o 7.4 deixa a L3 e a DDR baixas, e nada o corrige. É a hipótese mais forte de ganho de CPU ainda sem teste, e o `mem_bench` foi feito para prová-la ou derrubá-la.

### Matriz de experimentos

| Etapa | O que responde | Ferramenta | Estado |
|---|---|---|---|
| M0, mapa | quem controla cada domínio na sua unidade | `tools/soc_map.py` | pronta, falta o aparelho |
| M1, sensibilidade | quanto a latência de cada nível muda com o relógio | `tools/mem_bench.py`, com `--limit` | pronta. A sonda roda em arm64 na VM, com soma conferida |
| M2, concorrência | quem rouba banda de quem | a sonda junto com jogo, vídeo e câmera | pronta, falta o aparelho |
| M3, intervenção | um ajuste por vez, com volta | `--option gpu-bw-boost`, `tools/bench_sustained.py --set` | pronto para a GPU. Para a CPU espera o M1 |
| M4, acima da tabela | há controle além do teto? | - | **não há**. Encerrado |
| M5, custo dividido | quanto a CPU rouba de calor da GPU | pares com `--limit` na CPU e jogo longo | pronta, falta o aparelho |

O M1 responde à pergunta do `memlat` assim: com a CPU 7 a 1,8 GHz, meça a latência de 128 MiB. Depois meça com ela no topo. Se a latência cair muito mais do que o relógio explica, a DDR estava baixa, e vale escrever o patch.

```bash
tools/mem_bench.py run --alias r8q-a --name topo --out ~/r8q-memoria
```

```bash
tools/mem_bench.py run --alias r8q-a --name cpu-1804 --limit 7:1804800 --out ~/r8q-memoria
```

```bash
tools/mem_bench.py report ~/r8q-memoria/cpu-1804.json --base ~/r8q-memoria/topo.json
```

Não escrevi o patch antes da medida. Subir a DDR sem prova gasta energia o tempo todo.

## GPU

O caminho inteiro e os limites estão em [OC-R8Q.md](OC-R8Q.md#gpu-o-caminho-de-um-pedido). Aqui fica o que muda desempenho sem overclock.

**Classe do chip.** O driver conhece os fusíveis 0 a 3. As tabelas da Samsung, da OnePlus e da Xiaomi têm também o 4, com 670 MHz. No port, esse chip para em 587.

**Banda com a GPU segurada.** Cada relógio pede uma banda fixa. O driver da Samsung sobe o pedido quando a GPU espera pela memória: a 525 MHz, de 6,2 para 10,9 GB/s. Com a GPU livre isso quase não aparece, porque o relógio sobe e traz banda junto. Com o aparelho quente o calor segura o relógio em 525 ou menos, e a GPU fica com a banda menor até o fim do jogo. O `gpu-bandwidth` pede a banda maior só quando a GPU está 90% ocupada por 50 ms **e** não pode subir de relógio. A regra não olha o contador de memória, então pode gastar à toa em jogo que só calcula. Precisa de sessão longa para decidir.

**ACD.** A Samsung liga o relógio adaptativo com uma tabela por ponto. O port não. Os valores são os dela. O risco é o firmware recusar, porque o driver original manda a tabela em outra ordem.

**Resposta do governador.** O patch `0011` deixa comparar o piso de 50% com 100, que é deixar o TrustZone decidir. Isso é carga, não parte da frequência. Os testes em `tests/gpu_governor` cobrem todas as classes, amostra vazia, contador no limite, recusa do firmware e volta da suspensão. A conta vezes 100 só estoura com 275 segundos de trabalho seguido, e a leitura é a cada 10 ms. Não há o que corrigir.

**Antecipação.** Não achei atraso entre o envio do quadro e a banda: o pedido sai junto com a troca de relógio. Se um trace no aparelho mostrar os primeiros quadros esperando, o lugar certo é o `msm_devfreq_boost()`, e a câmera já é dona do `min_freq`.

## Memória virtual

O teste é o [run_mem.py](../tests/vm/run_mem.py). Cada página tem um conteúdo que só ela pode ter, e toda leitura confere.

| Medida | Controle | `zram-lz4` | `mm-prefetch` | `mglru-fg` | Série inteira |
|---|---:|---:|---:|---:|---:|
| Instruções para uma página sair | 32.271 | 32.215 | 32.271 | 32.285 | 32.231 |
| Instruções para ela voltar | 15.117 | 15.194 | 15.117 | 15.079 | 15.156 |
| Ler 16 páginas com outro comprimindo, mediana | 249 µs | 239 µs | 249 µs | 249 µs | 238 µs |
| O mesmo, P95 | 278 µs | 250 µs | 278 µs | 277 µs | 250 µs |
| Páginas relidas por troca de app | 456 | 493 | 413 | 449 | 427 |
| Sequências de apps em que releu menos que o controle | - | 3 de 8 | 6 de 8 | 4 de 8 | 4 de 8 |
| Páginas com conteúdo trocado | 0 | 0 | 0 | 0 | 0 |

As quatro primeiras linhas contam instruções e se repetem. As páginas relidas são a média de oito sequências de apps, iguais nos cinco kernels. **Nenhuma diferença delas passa do ruído**: o `mm-prefetch` não decide nada e deu −9%.

**Integridade.** Seis processos usam 125% da memória livre, com fork, memfd, `madvise`, mudança de endereço, cgroups que morrem e o MGLRU desligado e religado no meio. Nenhuma página trocada em nenhum kernel. Com a série inteira sob KASAN e lockdep, também nenhuma, e nenhum relatório.

**zram.** O custo por página não muda. O que muda é a espera: quem lê deixa de aguardar quem está comprimindo no mesmo núcleo. São 28 µs a menos no P95 de 16 páginas, pouco perto de um quadro de 16 ms. Por isso o grupo saiu do perfil de sessão longa.

O r8q usa LZ4 sem dicionário, sem writeback e sem recompressão. Dos 17 patches, cinco tocam esse caminho: `0022`, `0026`, `0029`, `0030` e `0031`. Os outros são de zstd, LZ4HC, dicionário, writeback e recompressão, e **não aceleram nada aqui**. Estão no grupo porque a série foi escrita em sequência.

**MGLRU-FG.** A ideia é guardar as páginas usadas com frequência. Aqui ela muda as releituras em −1,5%, com quatro sequências para cada lado. Oito megabytes por app é pouco para decidir: falta ver apps de verdade voltando com a memória cheia.

**Prefetch.** O arm64 tem `ARCH_HAS_PREFETCHW`, e o compilador emite `prfm pstl1keep` dentro de `evict_folios()`, onde `scan_folios()` foi embutida. A VM não tem cache, então nem o custo nem o ganho aparecem nela.

## 4.19 da comunidade contra 7.4

| Assunto | 4.19, `c95764ec` | 7.4, este port |
|---|---|---|
| Driver da GPU | KGSL, com interface própria | DRM/MSM e Mesa |
| Teto da GPU | 862 MHz na classe 0, com nível 280 | 587 na classe 0, com nível 256 |
| Tensão | tabela inteira abaixo da Samsung | a da Samsung |
| Banda da GPU | sobe por contador de espera | fixa por relógio. `gpu-bandwidth` cobre o caso quente |
| L3, LLCC e DDR | `memlat`, `bw_hwmon` e `cache_hwmon` | tabela por frequência e BWMON |
| CPU ao tocar | `CPU_BOOST`, por evento de toque | `power-hints`, pelo Android |
| Escalonador | PELT, EAS, `uclamp` com `UCLAMP_ASSIST` | EEVDF ou BORE, EAS, `uclamp` |
| LTO | `LTO_CLANG` | grupo `thinlto` |
| Memória | sem MGLRU | MGLRU |
| Tick | 300 Hz | 300 Hz |
| Root | variante com KernelSU | sem |

As receitas do KGSL não se aplicam: os nós de sysfs, o formato da tabela e o dono do pedido de banda são outros. O que vale trazer é a ideia do `memlat`.

## O que não li e o que não testei

- `lore.kernel.org`, LWN, `docs.kernel.org`, `source.android.com`, 4PDA e Reddit não abrem daqui. As referências de documentação vêm da pasta `Documentation` do próprio kernel. Os relatos de 896 e 905 MHz ficam como relato.
- GPU, painel, UFS, PMIC, RAM e bootloader não existem na VM.
- Nenhum trace do Android foi analisado, porque nenhum existe.

## Ordem sugerida no aparelho

Um por vez, sempre contra `reference`, e só depois de o controle iniciar e passar em [status.md](status.md#primeiro-boot).

1. `soc_map.py`: a classe da GPU, os pontos da RAM e os níveis de tensão. Dez minutos, e decide metade das perguntas.
2. Ruído A/A de trinta minutos, para saber o que é ganho.
3. `preempt`, na build de referência: `measure.py --option preempt`. `cpu-shares` só com a build do grupo, porque ele traz o `sched-proxy` junto.
4. `binder-prio`, na cortina, na troca de apps e em um jogo.
5. `sched-bore`, no jogo que você usa.
6. `gpu-bandwidth`, na mesma build, ligando e desligando com `--set gpu-bw-boost`.
7. `cpu-rampup`, com `measure.py --option cpu-rampup`, na rolagem e na abertura de apps.
8. `gpu-acd`, com a imagem anterior pronta para voltar.
9. `mem_bench.py`, para decidir se o `memlat` merece um patch.
10. Os vencedores juntos. Otimizações que ganham sozinhas podem se atrapalhar.
