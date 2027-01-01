# Resultados

Tudo daqui saiu de uma máquina virtual em 2027-01-01. **Nada é desempenho de telefone.** Como ler os números está em [RESEARCH-7.4.md](../../docs/RESEARCH-7.4.md#como-ler-os-números-da-vm).

## Até onde cada grupo chegou

| Grupo | Patches | Aplica | Compila | Boot na VM | CPU simulada | Memória | O que falta |
|---|---:|---|---|---|---|---|---|
| `reference` | 59 | sim | 0 avisos | 99 de 99 | 22 de 22 | 14 de 14 | Aparelho: o controle ainda não iniciou em nenhum |
| `sched-balance` | 2 | sim | 0 avisos | 99 de 99 | 16 de 16 | - | Aparelho. Sem diferença na CPU simulada, então não é prioridade |
| `sched-slice` | 1 | sim | 0 avisos | 99 de 99 | 16 de 16 | - | Um trace que mostre o Android repetindo essa chamada muitas vezes por segundo |
| `sched-pelt` | 1 | sim | 0 avisos | 99 de 99 | 21 de 21 | - | **Recusado aqui**: com 16 ms, a rolagem de 4 ms por quadro atrasa 50%, contra zero |
| `sched-bore` | 1 | sim | 0 avisos | 99 de 99 | 22 de 22 | - | Aparelho: jogo com câmera gravando |
| `sched-hz1000` | 1 | sim | 0 avisos | 99 de 99 | 18 de 18 | - | **Recusado aqui**: o jogo disputado atrasa 100% dos quadros, contra 79% do controle |
| `cpu-rampup` | 2 | sim | 0 avisos | 99 de 99 | 22 de 22 | - | Aparelho, com consumo: gasta 27% mais relógio em carga leve |
| `cpufreq-fast` | 1 | sim | 0 avisos | 99 de 99 | 18 de 18 | - | Aparelho: `cpuinfo_cur_freq` acompanha o pedido? |
| `zram-lz4` | 17 | sim | 0 avisos | 99 de 99 | - | 14 de 14 | Aparelho. Não toca no escalonador, por isso sem a parte de CPU |
| `mglru-fg` | 22 | sim | 0 avisos | 99 de 99 | 16 de 16 | 14 de 14 | Aparelho, com apps grandes voltando. Oito sequências não mostraram ganho |
| `mm-prefetch` | 1 | sim | 0 avisos | 99 de 99 | - | 14 de 14 | Aparelho: a VM não tem cache |
| `gpu-fuse4` | 1 | sim | 0 avisos | 99 de 99 | 16 de 16 | - | Aparelho com fusível 4. A VM não tem GPU |
| `gpu-acd` | 1 | sim | 0 avisos | 99 de 99 | 16 de 16 | - | Aparelho: só o firmware da GPU diz se aceita |
| `gpu-bandwidth` | 2 | sim | 0 avisos | 99 de 99 | 16 de 16 | - | Aparelho quente. A lógica tem teste em `tests/gpu_governor` |
| `gpu-turbo` | 3 | sim | 0 avisos | 99 de 99 | 16 de 16 | - | Laboratório, uma unidade por vez |
| `thinlto` | 2 | sim | 0 avisos | 99 de 99 | 18 de 18 | - | Aparelho: ninguém mediu ganho, e custa 1 MiB da folga de boot |
| `cpu-low-opps` | 2 | sim | DTB | - | 18 de 18 | - | Aparelho: a tensão desses pontos. Só muda o DTB, que o boot na VM não usa, e o perfil de consumo. Pelos números do LineageOS não compensa |
| `binder-prio` | 2 | sim | 0 avisos | 99 de 99 | 29 de 29 | - | Aparelho: cortina e troca de apps |
| `sched-proxy` | 1 | sim | 0 avisos, com a série inteira | - | - | - | A rodada do grupo sozinho. Na série inteira ele passa em tudo. No aparelho: a interface espera mutex do kernel? |
| `cpu-shares` | 1 | sim | não se aplica | - | - | - | Aparelho, com apps atualizando e de olho no pior quadro. Só muda o `init` da ROM: a VM aplicou os mesmos pesos à mão |
| `rust-inline` | 2 | sim | 0 avisos, com a série inteira | - | - | - | KASAN, e a rodada do grupo sozinho. Na série inteira, com o Clang da ROM, passa |
| `afdo-collect` | 1 | sim | configuração e objetos do ETM e do escalonador | - | - | - | Aparelho de laboratório com o ETM destrancado. Sem ele não há o que gravar, então a imagem inteira não foi compilada |

A série inteira junta passa em 99 de 99, 47 de 47 e 14 de 14. Com KASAN, lockdep e kmemleak, em 99 de 99, 39 de 39 e 9 de 9, sem nenhum relatório além dos que o teste provoca.

## Arquivos

| Arquivo | O que é |
|---|---|
| [vm.json](vm.json) | Cada verificação e cada medida, por grupo |
| [reference.config](reference.config) | Configuração resolvida do controle, pelo `tools/build_kernel.sh` |
| [config-por-grupo.diff](config-por-grupo.diff) | O que cada grupo muda nela |
