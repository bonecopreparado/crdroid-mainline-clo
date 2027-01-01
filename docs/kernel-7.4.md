# Linux 7.4 no r8q

O kernel do port é o fork da Vanadium para o SM8250: o Linux v7.4 com 385 commits em sequência, sem merges. Esta página diz de onde vem cada série, o que ela pode quebrar, o que foi decidido e como foi testado. A lista commit por commit está em [kernel-7.4-commits.csv](../research/kernel-7.4-commits.csv).

**Situação em 2026-12-31**

- Compila com a configuração diária sem nenhum aviso: `Image`, DTB, DTBO e 275 módulos.
- Dez correções e uma chave de teste deste repositório entram por cima do fork. Módulo de outra build volta a ser recusado, a GPU volta à tabela gravada em cada chip e a carga passa a respeitar a temperatura da bateria. Um boot que falha agora vai para o recovery, e um recovery com o kernel da Samsung consegue ler o console da última execução.
- Na VM, o kernel corrigido passa nas 99 verificações, inclusive compilado com KASAN e lockdep. O fork em `cb117b4283a5`, sem as correções, falha em 30 de 95.
- O KASLR está ligado na configuração e mesmo assim não funciona neste aparelho, porque o bootloader entrega a semente zerada.
- **Nenhum kernel deste repositório iniciou em um aparelho.** Quando o resultado vem do autor do commit, o texto diz "o autor relata".

| Fonte | Valor |
|---|---|
| Base | [v7.4](https://github.com/torvalds/linux/tree/87b69755cfd30f028f8f8822a7f1ea88036f7d88), `87b69755cfd3`, de 2026-12-20 |
| Ponta do fork | [`a7ffdddc4c`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/a7ffdddc4caa1807386d6582ad9260d5d7a9231f), de 2026-12-31 |
| Diferença | 385 commits, 389 arquivos, +59.131/−1.231 linhas |
| Versão 7.4.y | Nenhuma publicada. O ramo `linux-7.4.y` do espelho [gregkh/linux](https://github.com/gregkh/linux) ainda aponta para o v7.4. O kernel.org está bloqueado no ambiente onde isto foi feito |

Quando sair a 7.4.1, ela entra em um ramo separado, com os mesmos testes desta página. `cb117b4283a5`, o recorte da branch `r8q-7.4-bringup`, continua sendo a base conhecida para bisect.

## O que entrou em 31 de dezembro

Doze commits, todos do mesmo autor, publicados depois do recorte. Entraram os doze.

| Commit | O que muda | O que o autor relata | O que foi visto aqui |
|---|---|---|---|
| [`4f698571c2`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/4f698571c24f466cdd5fa46e0020eefd149194eb) e [`8a77366869`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/8a77366869fd7f9a583249f38e8799d3ec28e0c9) | Se o firmware do Wi-Fi não volta depois de uma queda, o driver tenta de novo em vez de seguir com memória já liberada | Um telefone caiu com panic quando o link se perdeu na suspensão. No S20 FE, com um, dois ou todos os reinícios falhando de propósito, não houve mais panic | A máquina de estados foi lida inteira. Há limite: cinco falhas seguidas, ou três em 20 s, e o Wi-Fi desliga. Abrir a interface durante a recuperação pode esperar até 25 s |
| [`f66cd90304`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/f66cd90304bf8880b72b65a38741e5c2a7518737) | Um fone USB-C não conta mais como carregador | Os registros de um testador mostram as duas causas. **Não testado com um fone** | Combina com o patch 0004: a carga só vale com energia de fora. Um carregador que demora mais de 300 ms para ligar os 5 V, sem PD e sem se identificar, pode ser tomado por fone |
| [`65e8ed3320`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/65e8ed332020fa1a55a9f7dd97625f2d9f953b2d) | A GPU sobe o relógio quando a carga passa de 50%, mesmo que o TrustZone peça menos | Ao abrir e fechar a cortina, os quadros perdidos caem de 40 a 47% para 10%. Nenhum jogo testado | Os números não valem para este port. Ver [o piso da GPU](#o-piso-da-gpu) |
| [`34236e8822`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/34236e8822022619f35dcd132e6f55270078b18b) | Equalizador do processador de áudio | Medido no S20 FE. Com ele desligado, o som não muda | Vem desligado, e nada no Android daqui o liga. O caminho padrão é o mesmo de antes |
| [`dcae8829f5`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/dcae8829f5ead5a7ad99d5661e964227c8351959) e [`a6ed0846fe`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/a6ed0846fe07787a9dd1c3f0bccdbafd8f413d59) | O amplificador não fica mais mudo quando o volume muda enquanto ele dorme, e o driver espera até 15 ms pelo firmware, em vez de 5 | No S20 FE, 24 de 24 reinícios depois de uma pausa voltaram a tocar | Só importa com o firmware carregado, e a partir daqui ele é |
| [`554f9776c1`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/554f9776c18d2371e3ed08664390fb4915f15000) | O firmware do amplificador recebe a calibração de fábrica do alto-falante | Sem ela, ele mede 150 °C em qualquer volume. Com ela, de 43 a 49 °C com som baixo e até 95 °C com música no máximo | Os campos, os valores padrão e a soma de conferência são os do kernel da Samsung. A calibração vem da partição `sec_efs` do próprio aparelho, que o port só lê |
| [`b2be3dca37`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/b2be3dca37063f66077fe2dcde44053d73698736), [`fcaff3489f`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/fcaff3489fd70b559fa5270ec2d45157ce996683), [`59171a57ac`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/59171a57ac99e80bfdedd3f7529c9e0a34eea551) e [`a7ffdddc4c`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/a7ffdddc4caa1807386d6582ad9260d5d7a9231f) | SoundBooster da Samsung no processador de áudio, só no alto-falante | 11 dB a mais com som baixo, igual com som alto | O arquivo real passa no validador do kernel, e nenhuma de 200 mil cópias corrompidas o fez ler fora da memória. Se o arquivo faltar ou o processador recusar, o som sai sem o efeito |

O DTB ganhou 44 bytes, com o nome do arquivo do SoundBooster. A configuração e a lista de módulos continuam iguais às do recorte.

### O piso da GPU

O autor mediu com a tabela dele, que começa em 220 MHz. O patch 0003 devolve a tabela gravada em cada chip, que começa em 305 MHz. O trabalho que ocupava 60% da GPU a 220 MHz ocupa 43% a 305 MHz, abaixo do piso. A cortina de notificações talvez nem precise dele aqui.

Em jogo o piso pode custar. Se o TrustZone pedir sempre o degrau mais baixo, um jogo que ocupa 60% da GPU a 305 MHz passa a rodar a 422 MHz em média, sem ganhar um quadro. Isso é uma simulação com a função do próprio kernel, não uma medida.

O padrão continua o do autor. O patch 0011 deixa comparar os dois no mesmo aparelho, sem outra build. [Como medir](performance.md#o-piso-da-gpu).

## Correções deste repositório

| Patch | O que estava errado | Como foi provado |
|---|---|---|
| [0001](../patches/kernel/mainline/sm8250/0001-module-Restore-the-vermagic-and-symbol-version-check.patch) | [`1d292c39d2`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/1d292c39d22e1c9debf888391d3f3ef30270e825) e [`1d4ab416a4`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/1d4ab416a403920c71286a965f547a19c151cd26) faziam o kernel aceitar módulo com vermagic ou CRC de outra build. As estruturas podem ter outro tamanho, e a memória se corrompe. | Na VM, três módulos estragados de propósito carregam no fork e são recusados com o patch. O módulo certo carrega nos dois. |
| [0002](../patches/kernel/mainline/sm8250/0002-KernelSU-Do-not-enable-root-support-by-default.patch) | O KernelSU vinha ligado por padrão. | A `.config` final tem `CONFIG_KSU` desligado e `kernel_config.py check` recusa o contrário. |
| [0003](../patches/kernel/mainline/sm8250/0003-arm64-dts-qcom-sm8250-Restore-the-fused-GPU-operatin.patch) | [`f2a772e557`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/f2a772e557413921c198681a501197773de87efb) dava 680 MHz e tensão menor a toda GPU, sem olhar a classe gravada no chip. O v7.4 e a Samsung param em 525, 587 ou 670 MHz, conforme a classe. | O DTB compilado tem as frequências e as máscaras do v7.4, iguais às da Samsung. |
| [0004](../patches/kernel/mainline/sm8250/0004-power-supply-max77705-Follow-the-battery-temperature.patch) e [0005](../patches/kernel/mainline/sm8250/0005-arm64-dts-qcom-sm8250-samsung-r8q-Describe-the-batte.patch) | Nada parava a carga pela temperatura da bateria. O sensor está no conversor do PMIC, e o chip de carga não o enxerga. Eram até 3 A a 55 °C ou abaixo de zero. | 24 casos na VM, com o driver real contra um carregador simulado. O fork falha em 18. |
| [0006](../patches/kernel/mainline/sm8250/0006-usb-gadget-configfs-Do-not-free-the-driver-name-twic.patch) e [0007](../patches/kernel/mainline/sm8250/0007-usb-gadget-android-Remove-the-device-of-the-gadget-t.patch) | Sem memória, criar um gadget USB liberava o mesmo nome duas vezes. Remover um segundo gadget apagava o dispositivo do primeiro, e dormia com um spinlock preso. O boot normal cria um gadget só e não passa por aqui. | Na VM com KASAN, lockdep e falta de memória provocada, o fork gera os avisos e o kernel corrigido não. |
| [0008](../patches/kernel/mainline/sm8250/0008-arm64-dts-qcom-sm8250-samsung-r8q-Keep-the-console-w.patch) | [`13ee048ddc`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/13ee048ddcaf7956d20c3c93d054954b025f9276) mudou o lugar do console na memória que sobrevive a um reinício. Um recovery com o kernel da Samsung não o acha e grava por cima. O registro de um panic ele ainda lê, mas uma trava sem panic só deixa o console. | Na VM, o kernel cai, a memória é lida com o mapa da Samsung e o kernel inicia de novo. Com o patch, o registro e o console aparecem inteiros nos dois. Sem ele, a Samsung só acha o registro. |
| [0009](../patches/kernel/mainline/sm8250/0009-power-reset-qcom-pon-Drop-a-reboot-mode-once-it-has-.patch) e [0010](../patches/kernel/mainline/sm8250/0010-arm64-dts-qcom-sm8250-samsung-r8q-Pass-the-reboot-mo.patch) | O DTS não dizia como pedir o recovery ao bootloader, e o pedido se perdia. Quando o `init` do Android desiste, o aparelho reiniciava na mesma falha sem parar, e cada volta apagava o log da anterior. | Na VM, com o DTB do aparelho e um PMIC simulado, reiniciar para o recovery grava o valor que o kernel da Samsung usa, no mesmo registrador. O boot seguinte apaga o pedido, e o aparelho não fica preso no recovery. Sem o patch, nada é gravado. |

O [0011](../patches/kernel/mainline/sm8250/0011-devfreq-adreno_tz-Let-the-load-limit-be-changed-at-r.patch) não corrige nada. Ele só transforma em opção o piso de carga da GPU.

A reversão de cada um está em [series.json](../patches/series.json).

### O que muda na carga da bateria

Vale saber antes do primeiro teste, porque a carga pode parecer lenta sem estar com defeito.

| Bateria | Corrente | Tensão final |
|---|---|---|
| Até 0 °C | não carrega, volta em 2 °C | |
| 0 a 15 °C | 350 mA | 4,35 V |
| 15 a 42 °C | até 3 A | 4,35 V |
| 42 a 50 °C | até 1,5 A | 4,15 V |
| 50 °C ou mais | não carrega, volta abaixo de 48 °C | |
| Sem leitura do sensor | 350 mA, ou parada se já estava parada | |

- Cada limite tem 2 °C de folga para voltar. Na carga sem fio, a parada por calor é a 45 °C.
- No frio o port carrega mais devagar que a Samsung, que usa 400 mA até 5 °C e 1 A até 15 °C. Nas outras faixas o limite é igual ou um pouco menor que o dela.
- O temporizador de carga e o watchdog do chip continuam desligados, como no v7.4.
- Carregando de verdade, o aparelho não suspende. Com a carga completa, suspende.
- Uma carga terminada só recomeça ao reconectar o cabo. Isso já era assim no fork.
- No aparelho, compare `battery at N/10 C` no `dmesg` com `dumpsys battery`. Ninguém confirmou ainda que o sensor responde no recovery e com o aparelho desligado. Se não responder, a carga fica em 350 mA.

## Achados por tema

### Módulos

Com o patch 0001, `kernel/module/` fica idêntico ao do v7.4. Kernel e módulos são compilados juntos, e [check_modules.py](../tools/check_modules.py) confere vermagic, CRC de cada símbolo, dependências e `depmod`. Os 275 módulos têm o vermagic `7.4.0-r8q-crdroid+ SMP preempt mod_unload modversions aarch64`.

`CONFIG_MODULE_FORCE_LOAD` já estava desligado no fork e não ajudava: os dois commits revertidos aceitavam o módulo sem precisar dele.

Os módulos não são assinados. O crDroid os copia para outras partições depois da instalação, e não foi verificado se a assinatura sobrevive a esse caminho. Sem AVB, quem pode trocar um módulo também pode trocar o kernel, então a assinatura sozinha protegeria pouco.

### Root e depuração

- [`d841d7a651`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/d841d7a65107559f92c82cf79cdcfefb3822191e) traz 23.642 linhas do KernelSU. Elas não entram na build e **não foram revisadas**.
- O `libinit` do r8q ligava o ADB sem autorização e sobrescrevia o estado do boot informado pelo bootloader. A correção está em [patches/device/samsung/r8q](../patches/device/samsung/r8q) e [patches/device/mainline/common](../patches/device/mainline/common).
- Detector de travamento, CFI permissivo e console extra só existem na variante `lab`.

### Integração com o Android

- **USB.** O Android lê o estado em `/sys/class/android_usb/android0`. O patch do kernel comum do Android que cria esse caminho está no fork, com os dois defeitos corrigidos acima. A VM confere os eventos de ligar e desligar.
- **memfd e ashmem.** O ashmem saiu do kernel. [`50515a63e8`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/50515a63e8331fa48e1c3a229e1f73c372d9109f), [`98e11a944c`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/98e11a944c8089d50679afc064b51d536ce327a1) e [`cd0dc89a63`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/cd0dc89a632523b0c92f59af67e81acf581a819e) atendem as chamadas antigas em cima do memfd. A VM confere tamanho, proteção e a recusa de escrita.
- **`use_memfd.rc` não é necessário.** O `init.r8q.system.rc` já tem as mesmas duas linhas. Quem as lê é a `libcutils`.
- **PID 1 e troca de namespace.** O `fs/fs_struct.c` é o do v7.4, que já traz a correção que o guia da Mainline pede para o 7.3. Nada foi aplicado de novo. A VM troca a raiz e confere que o firmware continua acessível.
- **BPF.** Os rótulos do bpffs saem certos com `security/selinux/hooks.c` do v7.4, sem nenhum patch. Com a ordem antiga do arquivo, a VM acusa o erro.
- **Binder.** O 7.4 só tem o Binder em Rust. Ele depende de `RUST`, que com `MODVERSIONS` depende de `GENDWARFKSYMS`, que não funciona com LTO. Ligar `KERNEL_LTO` no crDroid tira o Binder da build sem aviso, e o Android não inicia. O `binder.impl=rust` da cmdline não tem quem o leia no kernel. Falta nele a herança de prioridade que o Android sempre teve: o grupo [`binder-prio`](RESEARCH-7.4.md#quem-espera-por-quem-o-binder) a devolve.

### Configuração

[kernel_config.py](../tools/kernel_config.py) repete o que o build da ROM faz: `defconfig`, dez fragmentos, um `olddefconfig` depois de cada um. Dos 1.456 pedidos dos fragmentos, 1.428 chegam iguais ao fim. Os outros:

| Situação | Símbolos | Efeito |
|---|---|---|
| Não existe mais no 7.4 | `ANDROID_BINDER_IPC`, `ANDROID_BINDERFS`, `ASHMEM`, `ASHMEM_RUST` | Substituídos por `ANDROID_BINDER_IPC_RUST` e `MEMFD_ASHMEM_SHIM`, ligados |
| Não existe mais no 7.4 | `DM_DEFAULT_KEY` | Criptografia de metadados. O `fstab` do r8q não a usa |
| Não existe mais no 7.4 | `NETFILTER_XT_MATCH_QUOTA2`, `_LOG` | Limite de dados do `netd`. **Em aberto:** falta ver o `netd` com o limite ativo |
| Não existe mais no 7.4 | `UID_SYS_STATS`, `CPU_FREQ_TIMES` | Estatística de bateria por aplicativo fica menos completa |
| Não existe mais no 7.4 | `NF_CT_PROTO_DCCP`, `NF_CT_PROTO_UDPLITE`, `SCHED_DEBUG`, `ARM64_PAN` | Protocolos removidos, ou recurso sempre ligado |
| Pedidos desligados que já não existem | `ANDROID_LOW_MEMORY_KILLER`, `ANDROID_PARANOID_NETWORK`, `BPFILTER`, `USELIB`, `MODULE_SCMVERSION` | Nenhum |
| Recusado na primeira vez, aceito depois | `RUST`, `GENDWARFKSYMS`, `ANDROID_BINDER_IPC_RUST`, `ANDROID_BINDER_DEVICES` | Nenhum. O `fixups.config` religa os quatro |
| Recusado | `FW_CACHE` | Fica ligado, e o Android pede desligado. A recuperação do Wi-Fi na volta da suspensão pode precisar do firmware já na memória. Testar depois que a suspensão funcionar |
| Recusado | `DEBUG_INFO_BTF` | O `fixups.config` o desliga em seguida, de propósito |
| Trocado por um fragmento posterior | `LOCALVERSION`, `FW_LOADER_USER_HELPER`, `BLK_DEV_LOOP_MIN_COUNT` | De propósito |
| Nome antigo | `CFI_CLANG` | O nome atual é `CFI`, ligado |

A lista do Android 6.12 é só uma referência de requisitos. São 260, e 12 não são atendidos: `FW_CACHE` e onze símbolos da tabela que já não existem. O nível 202604 pede o kernel 6.18 e a lista dele está publicada vazia. Nenhuma matriz conhece o 7.4, e por isso a árvore mantém `PRODUCT_OTA_ENFORCE_VINTF_KERNEL_REQUIREMENTS := false`. É uma checagem só da build: o Android em execução não a repete.

As 56 regras do que não pode mudar estão em [kernel-policy.json](../research/kernel-policy.json), com o motivo de cada uma.

### Proteções

O fragmento `disable-clang-hardening-features.config` desligava CFI e Shadow Call Stack, e saiu da lista do r8q. O `crdroid.config` liga as duas e mais as proteções de memória que o kernel comum do Android 17 usa:

| Proteção | Fork | Port | Prova na VM |
|---|---|---|---|
| CFI (kCFI), sem modo permissivo | desligada | ligada | chamada com protótipo errado é barrada |
| Shadow Call Stack | desligada | ligada | endereço de retorno trocado não é usado |
| FORTIFY_SOURCE | desligada | ligada | cópia maior que o campo é barrada |
| Memória zerada ao alocar | desligada | ligada | |
| Lista de blocos livres embaralhada e protegida | desligada | ligada | |
| Panic depois de um oops | desligado | ligado | um BUG vira panic e reinício |

**CFI em drivers que nunca rodaram com ele.** Uma chamada com o tipo errado derruba o kernel, e a árvore original vem com o CFI desligado. A build normal já avisa de conversão explícita, mas não de `enum` no lugar de `int`. Com esse aviso ligado, os 3.605 arquivos C da configuração do r8q saem limpos, e um erro plantado é acusado. O fork também não guarda função em campo sem tipo, que nenhum aviso alcança. [Como repetir](#como-repetir).

O panic depois do oops é obrigatório aqui. Com pseudo-NMI, o código do arm64 deixa a CPU sem interrupções depois de um BUG, e o aparelho congelaria sem guardar o log. O v7.4 faz o mesmo.

Exceções que ficaram:

| Opção | Estado | Motivo |
|---|---|---|
| `MODULE_SIG` | desligada | Ver "Módulos" |
| `KEXEC` | ligada | Padrão do arm64. Só root chama. Dá para desligar quando o boot for provado |
| `UBSAN` | desligada | Igual ao v7.4. Aumentaria o kernel, e ninguém mediu quanto |
| `RANDOMIZE_KSTACK_OFFSET` | compilada, desligada | `randomize_kstack_offset=on` a liga. Falta medir o custo |
| `SLAB_MERGE_DEFAULT` | ligada | Padrão do v7.4 |
| `SECURITY_DMESG_RESTRICT` | desligada | O SELinux do Android já proíbe o log do kernel a aplicativos |
| Detectores de travamento (soft, hard, tarefa, fila) | desligados | O `fixups.config` os desliga para economizar energia. Ligados em `lab`. O detector do RCU (21 s) e o watchdog do SoC continuam |

### SMMU, entropia e KASLR

- **SMMU.** A cmdline tem `arm-smmu.disable_bypass=0`. Um dispositivo sem domínio configurado acessa a memória direto, em vez de gerar falha. É um recuo de proteção, porque o padrão do kernel é barrar. Não sabemos qual dispositivo depende disso, nem se algum depende. Tirar o parâmetro só com o aparelho na mão e o log aberto.
- **Entropia.** O bootloader entrega `rng-seed` zerada. O v7.4 a contaria como aleatória e daria o gerador por pronto no instante zero. [`cb117b4283`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/cb117b4283a5a5302975430a9eddfed0175b78aa) a recusa e foi preservado. A VM inicia com a semente zerada e confere a mensagem. O autor relata o gerador pronto em 2,0 s. O gerador de hardware do SoC não alimenta o kernel: `qcom,prng-ee` só aparece na API de criptografia.
- **KASLR.** O mantenedor do r8q registra que o bootloader também zera a `kaslr-seed`. O processador não tem a instrução que substituiria a semente. Com essa entrada, o kernel compilado aqui responde `KASLR disabled due to lack of seed`. A correção da entropia não muda isso. No aparelho, confirme com `dmesg | grep KASLR`.

### Estabilidade

Estes commits mudam o kernel para qualquer aparelho, não só para o r8q. Um defeito neles aparece longe da causa.

| Commit | O que muda | Observação |
|---|---|---|
| [`c785351dd2`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/c785351dd21bcf7eb4000d0b62b5f8ef7c5789f4) | Uma probe adiada repete sozinha, sem acordar todas as outras | O commit não explica o caso. Se alguém deixar de ser acordado, o dispositivo fica parado em `devices_deferred` |
| [`551d8cca8a`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/551d8cca8ac82a1da7b999a988ef8be5dd91983a) | Repete uma IPI sem resposta depois de 250 ms | **Pode esconder a causa de um travamento.** A repetição não deixa rastro no log |
| [`16ce9b6d5e`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/16ce9b6d5ebc9dac98abaf791516cb88236879b8) | Alinha buffers grandes em no máximo 2 MB no espaço da IOMMU | Limite igual ao do kernel da Samsung, diz o autor. Ele relata que vídeos 4K e 6K passaram a alternar |
| [`3c5e213b3a`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/3c5e213b3af47f2fce799054ad7e8ae6667d3feb) | Relógio sem dono ganha o pai sem ligá-lo | Coberto pelo KUnit de `clk` |
| [`383edaf8f2`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/383edaf8f2e879ec9dfd1b64e609fc84582e7a82) | O PWM por relógio solta o relógio ao parar | |
| [`9d7a2bcc3e`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/9d7a2bcc3ece86b97bbe9045ae1963096850ab2e), [`f0d82bc4da`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/f0d82bc4da38e38eae34eb081fbf2eea7432960d) | O RPMh cancela pedido sem resposta | É o canal de tensões e relógios dos SoCs Qualcomm recentes |
| [`185c9960f5`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/185c9960f5a7f99c28157d3d4a6e66e7c1f93883), [`0a30180e08`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/0a30180e080ea3cb41bdcc21a6bea229e995f1aa) | UFS dorme e acelera em outros limites | Ver [ufs](#ufs-5-commits) |
| [`61333d9419`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/61333d9419a7054b1c79c43b732be7bc308ba36a) | Consulta o link PCIe a cada 2 ms, com o mesmo limite total | |
| [`9a924bfc96`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/9a924bfc96102072ee04b313a126b1437a142a84) | Mascara as interrupções globais do PCIe com o controlador desligado | |
| [`80b2e85b78`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/80b2e85b787cef350514753b16e8eabd1a1ae66c) | O MHI repete o pedido de firmware por até 5 s | |
| [`8a77366869`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/8a77366869fd7f9a583249f38e8799d3ec28e0c9) | Quem abre a interface de Wi-Fi espera a recuperação do firmware por até 25 s | A espera segura a trava de rede do kernel. Só acontece com o Wi-Fi já caído |
| [`7916224143`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/791622414344b0cf1dcba438473770b5bf2859ab) | Ignora anúncio de troca de canal parado há mais de 1 s | O Wi-Fi do v7.4 recusaria esse ponto de acesso |
| [`87acaebb08`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/87acaebb0826d6539fd71ad9eb1d8be087379c3b), [`2bd61b4049`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/2bd61b404940cf74186915dd55050aa69f1c26cc), [`e1949aa7a0`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/e1949aa7a0ae50011a012fe0c3bc2da4f9588e31) | DSI, buffers em cache e treino do DisplayPort | Todo aparelho com o driver `msm` |

As esperas longas do modem valem só para o r8q: até 50 s para o SDX55 ficar pronto e 2 s para ele dormir.

**Um defeito do próprio v7.4, achado por acaso.** Com `sched_verbose` na cmdline, o kernel libera os domínios antigos do escalonador e só depois apaga os arquivos do debugfs que apontam para eles, em `partition_sched_domains_locked()`. Quem lê `/sys/kernel/debug/sched/domains` nesse intervalo lê memória liberada, e o KASAN acusa. A ROM não usa essa opção, só o teste da VM, então não há patch aqui. Não a ligue no telefone.

### Tensões e frequências

O DTS foi lido inteiro e comparado com o da Samsung. Todos os reguladores ficam dentro das faixas dela, menos o L3C, 6 mV acima (1,056 V contra 1,050 V, o passo do regulador é 8 mV). Dois pontos para lembrar:

- O L18A liga em 0,8 V, e a Samsung pede 0,912 V para o DisplayPort. Outras placas do v7.4 usam a mesma faixa do port. É a primeira coisa a testar se o DisplayPort não funcionar.
- [`b26f214fa0`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/b26f214fa0acd1960b24a5ee7dfbacfe5a6ba9ad) tira os três pontos mais baixos dos núcleos pequenos (300, 403,2 e 518,4 MHz) sem dizer por quê. Pode custar consumo parado. É candidato a experimento, não a reversão às cegas.

### Avisos novos e antigos

Comparação com o v7.4 limpo, no mesmo compilador:

| Verificação | v7.4 | Fork com as correções |
|---|---|---|
| `dtbs_check` do DTB | 2 avisos do `dtc`, 0 de esquema | 1 dos 2, mais avisos novos: 16 dispositivos sem esquema publicado e 10 propriedades fora do esquema |
| `dt_binding_check` dos 7 esquemas alterados | | Exemplos válidos. `asahi-kasei,ak7375.yaml` tem um `else` sem `then` |
| `W=1` nos arquivos alterados | 0 em 133 | 4 em 159, todos de comentário de documentação |
| KUnit | 1.870 testes, 0 falhas, 8 pulados | igual |
| Analisador estático do Clang, no recorte `cb117b4283a5` | 37 em 124 | 47 em 151. Dos 10 novos, um era defeito de verdade, o do patch 0006 |

O único valor fora do esquema que afeta o hardware é a corrente do flash KTD2692: 1.000 mA contra 300 mA do esquema. É o valor do DTS da Samsung.

## As 37 séries

Regras para ler esta parte:

- **Origem** vem do campo de autor do Git. Trazem `Assisted-by`, a marca de ajuda de um modelo de linguagem, 154 dos 385 commits.
- **Teste** diz só o que foi feito aqui. Todas as séries compilam com a configuração diária, então "compilado" quer dizer que não houve mais nada além disso.
- **Decisão** "mantida" quer dizer que a leitura não achou motivo para tirar. Não quer dizer que funciona no aparelho.

### Android e núcleo

#### android (4 commits)

- **Origem:** Isaac J. Manjarres (2), Lee Jones (1) e fwlta (1). Vêm do kernel comum do Android.
- **O que faz:** evento de USB em `/sys/class/android_usb` e chamadas do ashmem em cima do memfd.
- **Depende de:** `ANDROID_USB_CONFIGFS_UEVENT` e `MEMFD_ASHMEM_SHIM`, ligados.
- **Risco:** dois defeitos em falta de memória e na remoção de gadget.
- **Decisão:** mantida, com os patches 0006 e 0007.
- **Teste:** VM, inclusive com KASAN, lockdep e falta de memória.

#### kernelsu (2 commits)

- **Origem:** s-k-y.e.
- **O que faz:** root dentro do kernel.
- **Depende de:** `KSU`.
- **Risco:** acesso total ao aparelho, em código que não revisamos.
- **Decisão:** desligada pelo patch 0002 e por `crdroid.config`.
- **Teste:** `.config` final. Os arquivos não são compilados.

#### modulos (2 commits)

- **Origem:** backslashxx (1) e s-k-y.e (1).
- **O que faz:** aceita módulo de outra build.
- **Depende de:** nada.
- **Risco:** corrupção de memória.
- **Decisão:** **revertida** pelo patch 0001.
- **Teste:** VM, com três módulos estragados e um certo.

#### cgroup (2 commits)

- **Origem:** fwlta.
- **O que faz:** deixa o `system_server` e o `lmkd` mudarem o perfil de CPU dos aplicativos sem ser root.
- **Depende de:** `ANDROID_CGROUP_PROFILES`, ligado.
- **Risco:** é uma exceção a uma regra do kernel. O código exige o UID certo, `CAP_SYS_NICE` e um alvo permitido.
- **Decisão:** mantida.
- **Teste:** VM, 9 casos: 3 permitidos e 6 negados.

#### nucleo (4 commits)

- **Origem:** fwlta (2) e s-k-y.e (2).
- **O que faz:** probe adiada, IPI sem resposta, alinhamento da IOMMU e registro do estado de uma CPU travada (só no r8q).
- **Depende de:** nada.
- **Risco:** alto alcance, ver "Estabilidade". A repetição de IPI pode esconder a causa de um travamento.
- **Decisão:** mantida.
- **Teste:** boot na VM com a cmdline do aparelho, KUnit de driver, PM e IOMMU.

#### semente (1 commit)

- **Origem:** s-k-y.e.
- **O que faz:** não conta `rng-seed` zerada como entropia.
- **Depende de:** nada.
- **Risco:** nenhum visto.
- **Decisão:** mantida e protegida por teste.
- **Teste:** VM, com a semente zerada.

#### reinicio (5 commits)

- **Origem:** s-k-y.e.
- **O que faz:** reinício a quente depois de um panic, para a memória do ramoops sobreviver.
- **Depende de:** a região do ramoops em `dts-memoria` e o watchdog `qcom-wdt` no primeiro estágio.
- **Risco:** o autor só testou por meio do U-Boot. Com o bootloader da Samsung não se sabe se o log sobrevive.
- **Decisão:** mantida, com os patches 0009 e 0010. Sem ela não há log de uma queda.
- **Teste:** a VM confere panic, reinício, o log lido no boot seguinte e o pedido de recovery no registrador do PMIC. Se a RAM do aparelho sobrevive à passagem pelo bootloader, e se ele obedece ao pedido, só o aparelho diz.

### SoC

#### clk (7 commits)

- **Origem:** s-k-y.e (3), fwlta (2) e zenzer0s (2).
- **O que faz:** mantém o relógio da tela no boot, solta o cristal quando a câmera dorme, dá ao vibrador a frequência dele.
- **Depende de:** nada.
- **Risco:** um relógio deixado ligado pelo bootloader e sem dono pode apagar cedo. O sintoma seria a tela apagada até o `msm` assumir.
- **Decisão:** mantida.
- **Teste:** KUnit de `clk`.

#### soc (5 commits)

- **Origem:** s-k-y.e (2), Milordick (1), fwlta (1) e zenzer0s (1).
- **O que faz:** revisão da placa lida da memória do bootloader, cancelamento de pedidos presos do RPMh, voto de memória em repouso e estatísticas de sono.
- **Depende de:** nada. A série `flash` usa a revisão da placa.
- **Risco:** o RPMh controla tensões e relógios. O autor de [`0d46d1d34c`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/0d46d1d34cffd8a450104ed3c1b34de2fcdf508a) avisa que a verificação no aparelho está pendente.
- **Decisão:** mantida.
- **Teste:** compilado.

#### geni (3 commits)

- **Origem:** Santiago Villavicencio (1), s-k-y.e (1) e fwlta (1).
- **O que faz:** DMA nos barramentos I2C do r8q.
- **Depende de:** `i2c_qcom_geni r8q_force_fifo=1`. Apesar do nome, o parâmetro força o DMA. O arquivo de opções vai para o ramdisk de boot e para o do recovery.
- **Risco:** sem o parâmetro, o autor relata que o toque e o `i2c-5` param.
- **Decisão:** mantida.
- **Teste:** compilado. O destino do arquivo foi verificado no Makefile.

#### sd (1 commit)

- **Origem:** Santiago Villavicencio.
- **O que faz:** limita o DMA do cartão SD a 32 bits, só no r8q.
- **Depende de:** nada.
- **Risco:** nenhum visto. Sem ele, o autor relata erro acima de 4 GB de RAM.
- **Decisão:** mantida.
- **Teste:** compilado.

#### ufs (5 commits)

- **Origem:** s-k-y.e (2), zenzer0s (2) e Milordick (1).
- **O que faz:** desliga o WriteBooster em um modelo de memória, dorme o link após 10 ms, solta o voto de energia na suspensão e acelera com carga menor.
- **Depende de:** nada.
- **Risco:** é o armazenamento. [`4008db88df`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/4008db88df9f65f74c45ba32bf1b37d72ab0148e) aborta a suspensão se não achar o ponto de operação. Os limites de [`0a30180e08`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/0a30180e080ea3cb41bdcc21a6bea229e995f1aa) são de desempenho e ninguém mediu aqui.
- **Decisão:** mantida.
- **Teste:** compilado. A exceção do WriteBooster vale só para `KLUDG4UHDB-B2D1`.

#### bindings (8 commits)

- **Origem:** s-k-y.e (7) e build (1).
- **O que faz:** documentação dos dispositivos novos.
- **Depende de:** nada.
- **Risco:** nenhum em execução. Ainda faltam 16 dispositivos.
- **Decisão:** mantida.
- **Teste:** `dt_binding_check`.

### Placa

#### dts (47 commits)

- **Origem:** s-k-y.e (24), fwlta (17), Milordick (4), EdwinHu-OvO (1) e Santiago Villavicencio (1).
- **O que faz:** descreve a placa: câmeras, áudio, modem, toque, NFC, USB-C, reguladores.
- **Depende de:** quase todas as outras séries.
- **Risco:** um nó errado impede o boot ou liga um componente com a tensão errada. Ver "Tensões e frequências".
- **Decisão:** mantida. O patch 0005 acrescenta os limites da bateria.
- **Teste:** `dtbs_check`, leitura completa contra o DTS da Samsung e aplicação do DTBO com `fdtoverlay`.

#### dts-memoria (9 commits)

- **Origem:** s-k-y.e (7), fwlta (1) e Santiago (1).
- **O que faz:** reserva a memória do TrustZone, do hipervisor da Samsung, da tela de início e do ramoops, e torna o DTB aceitável para o bootloader original.
- **Depende de:** nada.
- **Risco:** uma região esquecida derruba o SoC no meio do boot, sem log.
- **Decisão:** mantida, com o patch 0008.
- **Teste:** [check_boot.py](../tools/check_boot.py) confere `soc`, `__symbols__`, `msm-id`, o overlay e as regiões. Todas as que o DTS da Samsung reserva estão no DTB, com 121 MiB para o TrustZone. O `sm8250-samsung-r8q.dts` do v7.4 original não passa: faltam sete delas, entre elas parte do TrustZone.

#### gpu-opp (2 commits)

- **Origem:** s-k-y.e.
- **O que faz:** 680 MHz em toda GPU, e voto de banda de memória por frequência.
- **Depende de:** nada.
- **Risco:** o primeiro é overclock com tensão reduzida. O segundo não tem risco visto.
- **Decisão:** o primeiro foi **revertido** pelo patch 0003. O segundo ficou.
- **Teste:** leitura do DTB compilado.

### Energia e USB

#### carga (14 commits)

- **Origem:** fwlta (8), s-k-y.e (4), Milordick (1) e Santiago Villavicencio (1).
- **O que faz:** carga com fio e sem fio, energia para fora pela USB, medidor da bateria.
- **Depende de:** `usb-c`, que informa a corrente permitida.
- **Risco:** carregava em qualquer temperatura.
- **Decisão:** mantida, com os patches 0004 e 0005.
- **Teste:** VM, 24 casos, e falta de memória sob KASAN. A carga sem fio não foi testada nem pelo autor.

#### usb-c (11 commits)

- **Origem:** fwlta (6), s-k-y.e (4) e Milordick (1).
- **O que faz:** detecta cabo, carregador, fone e DisplayPort, e troca o papel da porta.
- **Depende de:** `carga` e `tela`.
- **Risco:** escolhe a maior tensão fixa até 9,5 V, com no máximo 2 A. Remover o driver com o cabo ligado usa memória já liberada, mas o Android não remove o módulo.
- **Decisão:** mantida.
- **Teste:** compilado. O driver da porta foi lido inteiro.

#### flash (5 commits)

- **Origem:** s-k-y.e (4) e fwlta (1).
- **O que faz:** LED da câmera. Escolhe entre KTD2692 e RT8547 pela revisão da placa.
- **Depende de:** `soc`.
- **Risco:** o tempo limite do flash é 1.835 ms, e o da Samsung é 1.049 ms. A lanterna continua acesa na suspensão, de propósito.
- **Decisão:** mantida.
- **Teste:** compilado.

#### vibra (3 commits)

- **Origem:** fwlta (2) e s-k-y.e (1).
- **O que faz:** liga o motor só durante a vibração.
- **Depende de:** a frequência nova em `clk`.
- **Risco:** nenhum visto. Só há vibração simples, sem efeitos.
- **Decisão:** mantida.
- **Teste:** compilado.

### Tela, GPU e toque

#### tela (11 commits)

- **Origem:** s-k-y.e (7), fwlta (2) e Milordick (2).
- **O que faz:** troca de 60 para 120 Hz sem reconfigurar tudo, buffers em cache, DisplayPort, retomada da memória da tela de início.
- **Depende de:** `painel`.
- **Risco:** a retomada da memória ([`54715b05da`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/54715b05da5a14ebd9cbdb9c4fc2bc1f10c20c9e)) só foi simulada pelo autor, sem teste no aparelho.
- **Decisão:** mantida.
- **Teste:** KUnit de DRM.

#### painel (10 commits)

- **Origem:** s-k-y.e (5), fwlta (4) e Santiago (1).
- **O que faz:** três painéis no mesmo driver, reconhecidos pelo identificador.
- **Depende de:** `tela`.
- **Risco:** o painel EA8076A, de unidades antigas, só faz 60 Hz sem compressão e precisa de outro `compatible` no DTS. Com o DTS atual ele não mostraria imagem correta.
- **Decisão:** mantida. Registre o painel de cada aparelho antes do teste.
- **Teste:** compilado.

#### zap (3 commits)

- **Origem:** s-k-y.e (2) e fwlta (1).
- **O que faz:** carrega o firmware que tira a GPU do modo seguro.
- **Depende de:** `msm r8q_zap_dyn=1` e o firmware `a650_zap`.
- **Risco:** cada tentativa que falha perde um buffer pequeno. O autor relata que carregar no endereço do DTS reinicia o aparelho.
- **Decisão:** mantida.
- **Teste:** compilado.

#### gpu-dcvs (12 commits)

- **Origem:** s-k-y.e (7) e Konrad Dybcio (5).
- **O que faz:** o TrustZone escolhe a frequência da GPU, e o kernel não deixa a carga passar de 50%.
- **Depende de:** chamadas ao firmware seguro. Sem elas, usa `simple_ondemand`.
- **Risco:** aceita até dez frequências no r8q. A tabela tem sete. O piso pode esquentar mais em jogo, ver [o piso da GPU](#o-piso-da-gpu).
- **Decisão:** mantida, com o patch 0011 para comparar.
- **Teste:** `tests/gpu_governor/run.sh` roda a conta do piso com os degraus de cada classe de chip.

#### touch (6 commits)

- **Origem:** s-k-y.e.
- **O que faz:** dois controladores, FTS5CU56A e ZT7650. Só o que está montado responde. Também fazem o papel de sensor de proximidade.
- **Depende de:** `painel` e `geni`.
- **Risco:** o autor marca o caminho do ZT7650 como não testado.
- **Decisão:** mantida.
- **Teste:** compilado.

#### digital (5 commits)

- **Origem:** fwlta (3), Santiago Villavicencio (1) e Santiago (1).
- **O que faz:** energia e reinício do leitor de digital, e `/dev/qseecom` para falar com o TrustZone.
- **Depende de:** bibliotecas da Samsung, sem licença publicada.
- **Risco:** abre um canal com o ambiente seguro. O acesso é de `system` e `drmrpc`, com rótulo próprio no SELinux.
- **Decisão:** mantida.
- **Teste:** compilado, e a política SELinux compilada com [check_sepolicy.py](../tools/check_sepolicy.py).

### Câmera

#### camss (11 commits)

- **Origem:** s-k-y.e (10) e fwlta (1).
- **O que faz:** recebe a câmera principal por C-PHY.
- **Depende de:** `clk` e `dts`.
- **Risco:** nenhum visto. Um sensor que não responde não esconde mais os outros.
- **Decisão:** mantida.
- **Teste:** compilado.

#### sensores (29 commits)

- **Origem:** s-k-y.e (18) e fwlta (11). As tabelas do IMX555 foram extraídas do firmware de câmera da Samsung.
- **O que faz:** IMX555 (principal), S5K3L6 (ultra-angular), HI847 (teleobjetiva) e IMX616 (frontal).
- **Depende de:** `camss`, `foco` e `dts`.
- **Risco:** são milhares de valores de registro sem documentação pública.
- **Decisão:** mantida. A origem das tabelas precisa ser resolvida antes de distribuir.
- **Teste:** compilado. A lógica foi lida, as tabelas não.

#### foco (7 commits)

- **Origem:** s-k-y.e (6) e fwlta (1).
- **O que faz:** motor das lentes, com a calibração gravada em cada módulo.
- **Depende de:** `dts`.
- **Risco:** sem calibração válida, usa o curso inteiro da lente e avisa no log.
- **Decisão:** mantida.
- **Teste:** compilado.

### Vídeo e áudio

#### iris (41 commits)

- **Origem:** fwlta (29), s-k-y.e (8), Rafael Kluska (2), Milordick (1) e Huber (1).
- **O que faz:** corrige o decodificador e o codificador de vídeo do SM8250.
- **Depende de:** `external/v4l2_codec2` com os 24 patches deste repositório.
- **Risco:** um vídeo que trava o firmware derruba os outros que estiverem abertos, e o serviço se recupera. Vídeo de 10 bits continua recusado.
- **Decisão:** mantida.
- **Teste:** compilado. Foi lida inteira.

#### audio (25 commits)

- **Origem:** s-k-y.e (14), fwlta (7), Timo (2), Milordick (1) e build (1).
- **O que faz:** alto-falantes com o firmware que os protege e o SoundBooster da Samsung, chamadas pelo modem, chamadas por Bluetooth e um equalizador, que vem desligado.
- **Depende de:** `mhi`, `qrtr`, o firmware do ADSP e os [cinco arquivos dos alto-falantes](../research/FIRMWARE.md).
- **Risco:** a chamada não tem cancelamento de eco nem de ruído: [`9b84bab787`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/9b84bab787caa6e8bb40aeab29c8adab924245a0) o desliga porque, sem calibração, o outro lado não ouve nada. Se o firmware do amplificador não carregar, o alto-falante fica mudo, e não desprotegido.
- **Decisão:** mantida.
- **Teste:** compilado. O validador do arquivo do SoundBooster rodou no computador com o arquivo real.

### Modem e redes

#### pcie (21 commits)

- **Origem:** s-k-y.e (17) e fwlta (4).
- **O que faz:** desliga e religa o link do modem na suspensão.
- **Depende de:** `mhi`.
- **Risco:** é a parte mais frágil da suspensão. O caminho padrão ([`271809af96`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/271809af96cc02541819b79700fd2bd3ba2a92f0)) entrou sem explicação no commit. Se falhar uma vez, o driver volta para o modo que gasta mais.
- **Decisão:** mantida.
- **Teste:** compilado.

#### mhi (35 commits)

- **Origem:** fwlta (19), s-k-y.e (14) e Timo (2).
- **O que faz:** firmware, recuperação e canais do modem SDX55, e o canal de voz com o ADSP.
- **Depende de:** `pcie` e o serviço `sdx55_sahara`.
- **Risco:** o serviço grava a cópia da EFS do modem. Os patches do device guardam a cópia anterior. O canal de voz mapeia para o modem o endereço que o ADSP pedir.
- **Decisão:** mantida.
- **Teste:** compilado. O serviço tem teste próprio em `tests/sahara/run.sh`.

#### qrtr (7 commits)

- **Origem:** s-k-y.e (5) e Timo (2).
- **O que faz:** liga o modem aos outros processadores.
- **Depende de:** `mhi`.
- **Risco:** a fila de repasse não tem limite de tamanho.
- **Decisão:** mantida.
- **Teste:** compilado.

#### wifi (13 commits)

- **Origem:** fwlta (8) e s-k-y.e (5).
- **O que faz:** mantém o Wi-Fi conectado na suspensão e recupera o firmware perdido.
- **Depende de:** `pcie`.
- **Risco:** [`04b5820a4d`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/04b5820a4dee5512ca1f72ea9611405e7b148618) desfaz [`534aa18569`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/534aa185698295088af70d39af02ff3ddcaf2802). O autor relata que uma falha logo após o link subir ainda atrasa a volta em mais de um minuto. Depois de cinco reinícios falhos o Wi-Fi desliga.
- **Decisão:** mantida.
- **Teste:** KUnit de `cfg80211` e `mac80211`.

#### bt (2 commits)

- **Origem:** fwlta.
- **O que faz:** envia ao voltar os comandos feitos durante a suspensão.
- **Depende de:** nada.
- **Risco:** [`abf10f1e65`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/abf10f1e65d1febc961e619f95077265eb85087d) vale para todo controlador Bluetooth.
- **Decisão:** mantida.
- **Teste:** compilado.

#### nfc (7 commits)

- **Origem:** fwlta (4) e s-k-y.e (3).
- **O que faz:** descobre se o chip é NXP ou Samsung e expõe o canal que o HAL usa.
- **Depende de:** `dts`.
- **Risco:** os dois chips dividem os mesmos pinos. Cada driver procura o seu com o barramento travado e solta os pinos se não achar.
- **Decisão:** mantida.
- **Teste:** compilado.

## Defeitos pequenos que ficaram como estão

Nenhum aparece em uso normal. Estão aqui para quem mexer nesses arquivos.

- `max77705_usbc.c`: o `remove` solta a porta e as chaves antes de cancelar os trabalhos agendados.
- `mhi/host/uci.c`: dois leitores ao mesmo tempo dividiriam o mesmo buffer. Um buffer recebido com erro não volta para a fila.
- `mhi/host/satellite.c`: a busca do controlador não segura uma referência. Não leia `/sys/kernel/debug/mhi_satellite` em laço.
- `qcom_qseecom_user.c`: um sinal durante a espera de um serviço aborta o pedido ao TrustZone.
- `q6voice-mhi.c`: cada reinício do ADSP perde uma página de memória.
- `q6mvm.c`: se a criação dos dispositivos filhos falhar, um ponteiro global fica apontando para memória liberada.
- `fts5cu56a.c` e `zinitix.c`: um erro repetido de I2C na interrupção não tem limite.
- `android_configfs_uevent.c`: a função que remove o dispositivo de uma função USB lê a memória depois de liberá-la. Ninguém a chama.
- `iris`: o reinício de H.264 imprime uma linha `iris-reuse` por vez, mesmo sem erro.

## O que não foi lido

- As tabelas de registro dos sensores: `imx555-regs.h`, com 4.215 linhas, e as que ficam dentro de `imx616.c` e `s5k3l6.c`. São valores sem documentação pública.
- Os bytes de inicialização e de compressão (PPS) de cada painel.
- O código do KernelSU, que não é compilado.

O resto dos 385 commits foi lido, linha por linha. Leitura não substitui teste: ela não acha erro de temporização nem de hardware.

## Como repetir

A partir da raiz deste repositório, com o checkout Android já sincronizado em `$ANDROID_WS`:

```bash
tools/patches.py apply --workspace "$ANDROID_WS"
```

```bash
tools/kernel_config.py generate --workspace "$ANDROID_WS" --out "$HOME/r8q-config"
```

```bash
tools/kernel_config.py check --config "$HOME/r8q-config/.config"
```

Este compila o kernel com o aviso de tipo que a build normal não liga. Qualquer linha com `incompatible function pointer types` é uma chamada que o CFI vai barrar:

```bash
make -C "$ANDROID_WS/kernel/mainline/sm8250" O="$HOME/r8q-config" ARCH=arm64 LLVM=1 LLVM_IAS=1 KCFLAGS=-Wincompatible-function-pointer-types-strict -j"$(nproc)" Image modules
```

Para a VM, o mesmo gerador recebe [vm.config](../tests/vm/vm.config) por cima, em outro diretório:

```bash
tools/kernel_config.py generate --workspace "$ANDROID_WS" --out "$HOME/r8q-vm" --extra tests/vm/vm.config
```

```bash
make -C "$ANDROID_WS/kernel/mainline/sm8250" O="$HOME/r8q-vm" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j"$(nproc)" Image modules
```

```bash
tests/vm/run_vm.py --kernel-out "$HOME/r8q-vm"
```

Com [debug.config](../tests/vm/debug.config) por cima, os mesmos testes rodam sob KASAN, lockdep e kmemleak. Levam cinco minutos em vez de quarenta segundos.
