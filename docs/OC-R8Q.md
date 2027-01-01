# Overclock no r8q: limites, provas e laboratório

**Situação em 2027-01-01**

**900 MHz na GPU: bloqueado.** Nenhum código que li usa 900 MHz exatos. Os vizinhos existem em outros aparelhos, mas ninguém publicou a tensão que esta GPU precisa. A tabela da Qualcomm para a Adreno 650 acaba em 670 MHz. O [validador](../tools/gpu_opp.py) recusa todo ponto acima disso, mesmo que alguém o ponha no DTS.

**O que o laboratório testa hoje:** 670 MHz em um chip que a Samsung segura em 587. É overclock nesse chip, com par de frequência e tensão que a Qualcomm usa nas outras classes. Nada foi testado em telefone.

**CPU, L3, LLCC e DDR:** sem overclock possível pelo kernel. O teto está em tabela gravada no hardware ou no firmware, e o driver só escolhe um índice.

## Os rótulos

| Rótulo | Quer dizer |
|---|---|
| encontrado apenas em relato | alguém escreveu que usa. Sem código nem medida |
| configurado | existe em um código publicado. Não prova que rodou |
| solicitado | o kernel pediu, e o contador do hardware não confirmou |
| observado | o contador confirmou, com cálculo certo |
| sustentado | observado em 90% da segunda metade de um teste de dez minutos ou mais, sem limitação |
| instável | cálculo errado, erro da GPU, parada de segurança ou travamento |
| bloqueado | uma camada recusa, ou falta a prova mínima para tentar |
| não testado | poderia ser tentado, e ninguém tentou aqui |

O [oc_lab.py](../tools/oc_lab.py) dá o rótulo pelos dados. O resultado vale para a unidade testada e mais nenhuma.

## Limites por domínio

Unidades em colunas separadas, porque um pedido em kB/s não prova que a RAM mudou de relógio.

| Domínio | Quem manda | Teto | Unidade | Onde o teto está | Dá para passar? | Rótulo |
|---|---|---:|---|---|---|---|
| CPU 0 a 3 | EPSS | 1804,8 | MHz | LUT gravada, lida por `qcom_cpufreq_hw_read_lut()` | não: o driver grava só um índice em `PERF_STATE` | bloqueado |
| CPU 4 a 6 | EPSS | 2419,2 | MHz | a mesma | não | bloqueado |
| CPU 7 | EPSS | 2841,6 | MHz | a mesma. O DTS lista 3091,2, que é do 865+ e não está na LUT do 865 | não | bloqueado |
| Cache L3 | EPSS | 1612,8 | MHz | LUT, lida por `qcom_osm_l3_probe()` | não: `qcom_osm_l3_set()` grava um índice | bloqueado |
| LLCC | firmware AOP | não exposto | - | o BCM `SH0` leva um pedido de banda | não há controle de relógio | bloqueado |
| DDR | firmware AOP | 2736 | MHz | frequências treinadas pelo bootloader. O BCM `MC0` leva um pedido | não: o maior pedido só alcança o último ponto treinado | bloqueado |
| Banda da DDR | RPMh, no maior pedido de todos | 10.944.000 | kB/s | `sm8250.dtsi`, ponto mais alto da GPU e do Prime | pedir mais cai no mesmo ponto | bloqueado |
| GPU | firmware da GMU | 525, 587 ou 670 | MHz | máscara `opp-supported-hw`, pelo fusível do chip | só até 670, com o turbo de laboratório | não testado |
| UFS, PCIe | PHY e firmware | fixo por marcha | - | - | não vale: o que limita é latência de software | bloqueado |

O teto da LUT da CPU aqui é o do manual do Snapdragon 865. A lista real do seu aparelho sai do [soc_map.py](../tools/soc_map.py):

```bash
tools/soc_map.py --alias r8q-a --out ~/r8q-a.json --md ~/r8q-a.md
```

### CPU: pedido e entregue

O kernel mostra os dois, e só um é medida:

- `scaling_cur_freq` é o índice que o kernel pediu.
- `cpuinfo_cur_freq` lê `DOMAIN_STATE`, o relógio que o EPSS de fato usa. Quando o LMh corta por calor ou corrente, só este cai.
- O [mem_probe.c](../tools/mem_probe.c) mede uma terceira vez, por ciclos: uma cadeia de somas que gasta um ciclo por soma. Não depende de driver.

O `cpufreq-hw` tem um campo de núcleos ativos na LUT, para pontos que só valem com poucos núcleos ligados. No 865 o Prime está sozinho no domínio dele. O soc_map mostra esses pontos em `scaling_boost_frequencies`, se existirem.

### Memória física

As frequências que o bootloader treinou aparecem em `/sys/kernel/debug/qcom_smem/dram_frequencies`. Um topo de 2736 MHz indica LPDDR5, e um de 2133, LPDDR4X. A tabela da Samsung prevê as duas, então quem diz qual é a sua é o aparelho. Não achei interface que mude tempos ou tensão da RAM, e este projeto não grava em controlador de memória, PLL, PMIC nem firmware. O que resta é pedir o ponto certo na hora certa, e isso está em [RESEARCH-7.4.md](RESEARCH-7.4.md#memória-e-barramentos).

## GPU: o caminho de um pedido

| Camada | Função | Limite que ela impõe | O que aparece quando recusa |
|---|---|---|---|
| Fusível | `a6xx_set_supported_hw()` | escolhe a máscara. Fusível desconhecido cai na classe 0 | `missing support for speed-bin: 4` |
| Tabela OPP | `opp-supported-hw` no DTS | só ficam os pontos da máscara | o ponto não aparece em `available_frequencies` |
| Governador | `adreno_tz_start()` | 10 pontos no r8q. O TrustZone da Samsung não aceita mais | cai no `simple_ondemand` |
| Piso de carga | `adreno_tz_min_freq()` | nunca passa do maior ponto da classe | - |
| PM QoS | `msm_devfreq_init()` | calor, câmera e, no laboratório, o teto do turbo | `max_freq` menor |
| Tabela da GMU | `a6xx_gmu_build_freq_table()` | 15 pontos mais o desligado. Aqui são 7 ou 8 | `The GMU frequency table is being truncated` |
| Tensão | `a6xx_gmu_rpmh_arc_index()` | o nível tem que existir em `gfx.lvl` do cmd-db do aparelho. Entre dois níveis, usa o de cima | `Level 416 not found in the RPMh list` |
| Firmware da GMU | mensagem HFI com índice | programa o PLL. **O kernel não lê de volta** | nada. Só o contador mostra |
| Banda | ICC, depois da troca | a A650 não recebe tabela de banda: quem pede é o kernel | `interconnect_summary` |
| Calor | zonas `gpu-*` | reduz a 85 °C. Desliga o aparelho a 110 | `cooling_device`, `max_freq` |

Conferi truncamento, índice e arredondamento em cada uma. Com 8 pontos nada trunca. O índice 0 da GMU é a GPU desligada, e o driver nunca o escolhe com carga.

`cur_freq` repete o pedido. A prova independente é o contador `PERF_CP_ALWAYS_COUNT`, que anda um a cada ciclo da GPU. O 7.4 o entrega por `DRM_MSM_PERFCNTR_CONFIG`, e o [soc_sampler.c](../tools/soc_sampler.c) grava isso na coluna `gpu_real`.

## GPU: o que existe publicado

Níveis de tensão em unidades do RPMh. Nível maior é tensão maior.

| MHz | Nível | Onde | Aparelho | Rótulo |
|---:|---|---|---|---|
| 305 a 670 | 64 a 320, documentados | Samsung, OnePlus e Xiaomi, `kona-v2-gpu.dtsi` | todos | base deste port |
| 680 | 320 | fork da Vanadium antes do patch 0003, [`f2a772e557`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/f2a772e557413921c198681a501197773de87efb) | r8q | configurado |
| 725, 750, 800, 855, 905, 925 | 416, o mesmo para todos | [ROCKNIX `434bb028`](https://github.com/ROCKNIX/distribution/blob/434bb0281d03eecbca42fcb17e7d8da65f0d2fbe/projects/ROCKNIX/devices/SM8250/patches/linux/9998-gpu-tuning.patch), driver mainline | consoles portáteis, a maioria com ventoinha | configurado |
| 840 | **278** | [notkernel-oss `9cebaa0d`](https://github.com/notkernel-oss/not_samsung.sm8250-4.19/blob/9cebaa0d375a0499c1967fe9ab6311961edf2428/arch/arm64/boot/dts/vendor/qcom/kona-v2-gpu.dtsi), KGSL | r8q | configurado |
| 862 | **280** | [notkernel-oss `c95764ec`](https://github.com/notkernel-oss/not_samsung.sm8250-4.19/blob/c95764ec094ec0b54b0202cb457a984e63f8febc/arch/arm64/boot/dts/vendor/qcom/kona-v2-gpu.dtsi), KGSL | r8q | configurado |
| 896 | não sei | [tópico do 4PDA](https://4pda.to/forum/index.php?showtopic=1036730&st=2640) | - | encontrado apenas em relato, que não abriu daqui |
| 900 | - | nenhum | - | **bloqueado** |
| 905 | não sei | [Reddit](https://www.reddit.com/r/GalaxyS20FE/comments/1c2vs44/) | S20 FE | encontrado apenas em relato, que não abriu daqui |

Dois fatos derrubam a ideia de copiar uma dessas tabelas:

1. **O kernel comunitário pede menos tensão para 840 MHz do que a Qualcomm para 670.** São 278 contra 320. Ele rebaixa a tabela inteira: 400 MHz passa de 128 para 16. É undervolt com overclock, ajustado nos aparelhos de quem fez. Além disso, 278 não é um nível da escala do RPMh, e o driver sobe para o seguinte que o aparelho tiver. O valor do arquivo não é o que chega à GPU.
2. **O ROCKNIX usa a mesma tensão de 725 a 925 MHz.** Isso mostra que o firmware da GMU aceita a tabela, e não que alguém mediu cada ponto. O próprio patch diz que os degraus vieram do KonaBess.

Nenhuma das fontes traz contador, trace ou teste de integridade.

## O que falta para tentar 900 MHz

Quatro provas, todas da sua unidade:

| Prova | Como obter | Hoje |
|---|---|---|
| O aparelho tem o nível 416 | `gfx.lvl` no soc_map | falta ler |
| Alguém documentou o par, ou você mediu a margem | não há fonte. Margem se mede subindo aos poucos com prova de cálculo, e cada degrau é um risco seu | falta |
| O PLL chega lá | `gpu_real` no oc_lab | falta |
| O calor sai | `gpu_c` e `time-to-throttle` no bench_sustained | falta. Se o aparelho não sustenta 587 MHz por meia hora, 900 só vale para pico |

Em relação a 587 MHz, 900 são 53% a mais de relógio. Isso não vira 53% de FPS: a banda da DDR continua no teto.

```bash
tools/gpu_opp.py check --source <workspace>/kernel/mainline/sm8250 --unit ~/r8q-a.json --mhz 900 --level TURBO_L1
```

O comando diz qual camada bloqueia. Para os pontos da tabela acima, use `--known`.

## Laboratório: 670 MHz em chip de 587

Só em aparelho sem dados pessoais, com bateria boa e o caminho de volta testado.

Primeiro confira se vale para o seu chip. Se o soc_map já mostra 670 MHz, não há o que testar.

```bash
R8Q_PROFILE=oc-lab tools/build_rom.sh ~/android-r8q-oc
```

```bash
cd ~/android-r8q-oc && source build/envsetup.sh && export OUT_DIR=$(ls -d out-*-oc-lab-*) && breakfast r8q userdebug && m r8q-gpu-check
```

```bash
tools/oc_lab.py --alias r8q-a --unit ~/r8q-a.json --source ~/android-r8q-oc/kernel/mainline/sm8250 --check ~/android-r8q-oc/out-*/target/product/r8q/system/bin/r8q-gpu-check --ambient 24 --minutes 2 --out ~/r8q-oc
```

Comece com dois minutos. Se o rótulo for `observado`, repita com `--minutes 10 --run 2`.

O que protege o aparelho:

- O ponto nasce desligado e o kernel nunca o escolhe sozinho. No boot ele não vale.
- O coletor liga antes do teste e desliga em qualquer saída. Um reinício também desliga.
- Um travamento da GPU tira o turbo antes de ela voltar.
- O teste para com bateria a 45 °C, chip a 105 °C ou leitura de temperatura perdida. O desligamento do kernel a 110 °C continua ativo.
- Um bit errado na conta reprova o ponto.

Depois da prova, faltam as cargas que a conta não cobre: vídeo, câmera, troca de app e transição entre 60 e 120 Hz. Para imagem de referência em Vulkan e GLES, use os testes dEQP da própria árvore do Android. Não os rodei.

Os perfis de uso não recebem esse ponto, qualquer que seja o resultado.

## O que não é feito aqui

- Nenhuma tensão inventada nem copiada de outra unidade.
- Nenhuma escrita em regulador, PLL, PMIC, controlador de DDR, bootloader ou firmware.
- Nenhum sensor mascarado, nenhum limite térmico desligado, nenhum fusível falsificado.
