# Origem e decisão de cada correção

Comparação feita em 2026-12-31 entre os dez forks [samsung-sm8250-aosp-mainline](https://github.com/samsung-sm8250-aosp-mainline) e o crDroid 17.0. As contagens vêm de `git rev-list --left-right`, com os clones aprofundados até o ancestral comum. Usar os forks inteiros tiraria commits do crDroid em sete dos dez projetos, 1148 só em `frameworks/base`.

O que foi portado está em `patches/`, com autor original, base, teste e reversão em `patches/series.json`. A lista abaixo também traz o que ficou de fora e por quê.

Classes: **necessário** entra sempre; **opcional** depende de um grupo; **já integrado** existe no crDroid; **incompatível** contraria uma regra do port; **sem evidência** espera um teste no aparelho.


## packages/modules/Connectivity

Fork [`ad350889a7`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_modules_Connectivity/commit/ad350889a790325346ccf5455b3553cd90b34432), crDroid [`67ba40de1b`](https://github.com/crdroidandroid/android_packages_modules_Connectivity/commit/67ba40de1bf03a714c6cf0afc1d5c8e244ad6ed9), ancestral comum `7c04d86653`. Só no fork: 1. Só no crDroid: 7.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`ad350889a7`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_modules_Connectivity/commit/ad350889a790325346ccf5455b3553cd90b34432) | Yumi Yukimura | jniClatCoordinator: Do not crash on BPF SELinux context mismatch | **incompatível**. Troca `ALOGF` por `ALOGE`: a divergência de contexto continua, só deixa de derrubar o system_server. É esconder o sintoma. No v7.4 os rótulos do bpffs saem certos (tests/vm). A versão com a ordem antiga de `security/selinux/hooks.c` devolve `fs_bpf` em todos e o teste acusa. Se a assinatura aparecer no log, a causa está no kernel, no `genfscon` ou no loader. |

## system/core

Fork [`467bd4fbee`](https://github.com/samsung-sm8250-aosp-mainline/android_system_core/commit/467bd4fbeebcae6165a228d36541158b60adc243), crDroid [`0fdeb7fa07`](https://github.com/crdroidandroid/android_system_core/commit/0fdeb7fa0751da34ba766671bb653d99c282bc65), ancestral comum `65d661b1a5`. Só no fork: 1. Só no crDroid: 24.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`467bd4fbee`](https://github.com/samsung-sm8250-aosp-mainline/android_system_core/commit/467bd4fbeebcae6165a228d36541158b60adc243) | fwlta | init: accept existing USB gadget links to the requested function | **opcional, não portado**. Quando o link já aponta para a função pedida, o `symlink` do init falha com EEXIST, registra o erro e a ação segue. O patch só tira a linha do log. |

## hardware/interfaces

Fork [`b18c8fff96`](https://github.com/samsung-sm8250-aosp-mainline/android_hardware_interfaces/commit/b18c8fff96df1f3af2b7b81f58f464affad549b8), crDroid [`a10a565d47`](https://github.com/crdroidandroid/android_hardware_interfaces/commit/a10a565d478b24e483d495cb2736f77f72756c56), ancestral comum `a0221f1124`. Só no fork: 2. Só no crDroid: 6.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`9aa1173db6`](https://github.com/samsung-sm8250-aosp-mainline/android_hardware_interfaces/commit/9aa1173db6c2c1cccf27168dfa3b096406af2403) | fwlta | health: retry interrupted wake alarm reads and handle stale events | **opcional, não portado**. Nos dois casos novos (EINTR e EAGAIN) o código antigo também sai sem agir. Muda só a mensagem. |
| [`b18c8fff96`](https://github.com/samsung-sm8250-aosp-mainline/android_hardware_interfaces/commit/b18c8fff96df1f3af2b7b81f58f464affad549b8) | fwlta | bluetooth: recover from a stale session and a failed open | **necessário**. O r8q usa o HAL de Bluetooth padrão. Quando a abertura do HCI falhava, o código seguia com fd -1 e ainda informava SUCCESS. A sessão velha também impedia religar. |

## frameworks/native

Fork [`69aee73679`](https://github.com/samsung-sm8250-aosp-mainline/android_frameworks_native/commit/69aee73679fe29fe97eb512eb0405a5c5d38fd8e), crDroid [`f69b270f8e`](https://github.com/crdroidandroid/android_frameworks_native/commit/f69b270f8e7953ce831f75769a42c917dc72e12a), ancestral comum `2366c0f273`. Só no fork: 1. Só no crDroid: 46.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`69aee73679`](https://github.com/samsung-sm8250-aosp-mainline/android_frameworks_native/commit/69aee73679fe29fe97eb512eb0405a5c5d38fd8e) | Huber | egl: multifile: compare header against cached value size | **opcional**, grupo `shader-cache`. MultifileBlobCache::get() comparava o tamanho gravado com o do buffer de quem pede. O Mesa sempre pede 64 KiB, então todo shader menor dava falta. |

## frameworks/base

Fork [`848771567c`](https://github.com/samsung-sm8250-aosp-mainline/android_frameworks_base/commit/848771567cd129199b9ee3b6526e414c97b1a5cc), crDroid [`f900f4b551`](https://github.com/crdroidandroid/android_frameworks_base/commit/f900f4b55106e88a044d8a2175906db0f28ddd17), ancestral comum `a13cf5bff1`. Só no fork: 2. Só no crDroid: 1149.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`dd9abd04f2`](https://github.com/samsung-sm8250-aosp-mainline/android_frameworks_base/commit/dd9abd04f21f4adec5849adfe78a21875e5129e9) | fwlta | SystemUI: skip stale showKeyguard requests after leaving GONE | **já integrado**. O crDroid tem a mesma correção em [`5990c0d14d`](https://github.com/crdroidandroid/android_frameworks_base/commit/5990c0d14d5e4fefbb00c45f370478f9d632537b). |
| [`848771567c`](https://github.com/samsung-sm8250-aosp-mainline/android_frameworks_base/commit/848771567cd129199b9ee3b6526e414c97b1a5cc) | s-k-y.e | SystemUI: Allow dimming around the UDFPS dot while it is pressed | **opcional**, grupo `udfps`. Escurece a tela só enquanto o dedo está no leitor, em vez de durante toda a espera. O overlay do r8q já traz os valores. |

## external/v4l2_codec2

Fork [`7ea1e5bca9`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/7ea1e5bca9cfb604d5455797f9b30c15d5d97683), crDroid [`6685af1c65`](https://github.com/LineageOS/android_external_v4l2_codec2/commit/6685af1c65467d0b550d7b904418f65059bc3cbb), ancestral comum `6685af1c65`. Só no fork: 24. Só no crDroid: 0.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`2647d40db9`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/2647d40db96df8457f00ec16176346068e7dd962) | fwlta | v4l2_codec2: Pass zero dimensions for an unparsed bitstream | **necessário**. Antes de ler o fluxo, o código pedia ao driver um quadro de -1 por -1. O iris só trata 0 por 0 como tamanho desconhecido. |
| [`54d4f59cc6`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/54d4f59cc60b0f64a8fe82226d62e5e376a8dcc2) | fwlta | v4l2_codec2: Discover codec nodes beyond video9 | **necessário**. O código só procurava /dev/video0 a video9. A câmera (CAMSS) registra 14 nós, então o decodificador pode ficar além do 9. |
| [`cd3dcf00a6`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/cd3dcf00a6853080e4cd8de88dff2b1f295c2272) | fwlta | v4l2_codec2: Preserve the decoder crop across capture format changes | **opcional**. Preserva o recorte da imagem quando o formato muda. No iris não faz diferença, porque o driver já guarda o recorte. Faz parte da série linear de 24 commits que o autor testou junta. Um subconjunto novo seria uma combinação que ninguém testou. |
| [`9f6f0b06a0`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/9f6f0b06a0c4cf1e19fc896e8581d455630d8453) | fwlta | v4l2_codec2: parse VP9 frame headers safely in waitForDRC | **necessário**. O cabeçalho VP9 era lido com a máscara errada em show_existing_frame e no perfil 3. O decodificador esperava uma troca de resolução que não vinha. |
| [`3ad6fa6da1`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/3ad6fa6da10281b58ad675882c62a8f41b6aba72) | fwlta | v4l2_codec2: recycle stale block IDs across surface switches | **necessário**. Ao trocar de superfície, chegam blocos com ID novo e o decodificador parava por falta de buffer V4L2. |
| [`848e9e4bf0`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/848e9e4bf0aa2bb36cde7d8246ae8b8c111639e6) | fwlta | v4l2_codec2: increase VP9 output delay | **necessário**. O iris segura 9 buffers de saída em VP9 e o código declarava 8. |
| [`9ff7fb155b`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/9ff7fb155b34f06c8c34b3a7510af39c8488ae0f) | fwlta | v4l2_codec2: sync min output buffers with CCodec | **necessário**. O número mínimo de buffers era calculado com constantes antigas do CCodec. |
| [`5790e5b7c2`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/5790e5b7c2b645212899381986295c9c0b47bb33) | Huber | v4l2_codec2: use driver plane size for single-planar encoder input | **necessário**. O driver recusa um buffer menor que o próprio formato. O iris arredonda a altura do UV para 16 linhas e o total para 4 KiB. |
| [`2f1a318371`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/2f1a31837111dac14a8c0cceaf622cc18b44c32e) | Huber | v4l2_codec2: fallback to GOP period when key frame control missing | **opcional**. Usa o período do GOP quando o driver não aceita pedido de quadro-chave. O iris aceita. Faz parte da série linear de 24 commits que o autor testou junta. Um subconjunto novo seria uma combinação que ninguém testou. |
| [`f0c0ef5a8f`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/f0c0ef5a8fb454867351523c51cfb4b7e35d8de9) | Huber | v4l2_codec2: sync cached input dmabuf before decoder QBUF | **necessário**. O bloco de vídeo do SM8250 não enxerga o cache da CPU. Sem sincronizar, o decodificador lê dados velhos. |
| [`19ea956554`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/19ea95655495b8d178ca137289acd25d0ef48954) | Huber | v4l2_codec2: report decoder output delay dynamically | **necessário**. Se o firmware pede mais buffers que o declarado, o decodificador espera para sempre por um que não pode ter. |
| [`812c4ef889`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/812c4ef889720c2719a214aa1847948268080664) | Huber | v4l2_codec2: keep GOP size synced with key frame period | **necessário**. O iris recusa GOP 0 com EINVAL e o firmware fica com o período próprio. O comentário do commit diz que todo quadro vira quadro-chave, o que o código não confirma. |
| [`863a8b0fe1`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/863a8b0fe15f8ac5b11d224ce6cdaae7f2d3d2ce) | Huber | v4l2_codec2: report dropped frames on error buffers | **necessário**. Um quadro que o driver devolve com erro deixava o pedido correspondente aberto para sempre. |
| [`3ac7ab7008`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/3ac7ab70089d610fcdabaaf03beb98ac4aee692f) | Huber | v4l2_codec2: stop decoder after repeated error buffers | **necessário**. Com a sessão em erro, o iris devolve cada buffer na hora e o laço de reenvio não acabava. |
| [`2899f38b4f`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/2899f38b4f6e4242c5d65ce00ba8cb3837625952) | hiru | components: Decoder: Recycle output buffers of byte buffer clients | **necessário**. Quem lê os quadros por ByteBuffer derrubava o serviço no primeiro quadro, por ponteiro nulo. |
| [`b5c76cd0b8`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/b5c76cd0b85c4c9f97e3a185fbf678e6d5eb9ac7) | hiru | v4l2: Decoder: Continue without the initial EOS buffer if setup fails | **opcional**. Só vale para o driver Venus, que não é o usado aqui. Faz parte da série linear de 24 commits que o autor testou junta. Um subconjunto novo seria uma combinação que ninguém testou. |
| [`04cf20467f`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/04cf20467fb65df3bb143a0979b31a7db5601809) | s-k-y.e | v4l2_codec2: read the encoded data past the CPU cache | **necessário**. O codificador também não enxerga o cache. O autor viu cerca de uma em cada seis gravações falhar sem SPS. |
| [`2eb758043c`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/2eb758043c8df4c3f7a2038b60586d00d634fa2e) | s-k-y.e | v4l2_codec2: do not lock each input frame of the encoder | **opcional**. Evita limpar o cache do quadro inteiro a cada entrada do codificador. O autor mediu meio núcleo a menos em 2160p60; não há medida neste port. Faz parte da série linear de 24 commits que o autor testou junta. Um subconjunto novo seria uma combinação que ninguém testou. |
| [`0de526c006`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/0de526c0068e51015b0fa9857d8f424a8295b1b3) | s-k-y.e | v4l2_codec2: support H.264 up to level 6.0 | **opcional**. Recurso novo: H.264 até o nível 6.0 e 100 Mbit/s. Faz parte da série linear de 24 commits que o autor testou junta. Um subconjunto novo seria uma combinação que ninguém testou. |
| [`0188834a30`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/0188834a30c6c426fa9d7102d3b4dbb6171ed65f) | s-k-y.e | v4l2_codec2: play H.264 beyond 4K, survive refused frame rates | **necessário**. A codificação era abortada quando o driver recusava uma nova taxa de quadros. Também aceita vídeo acima de 4096 pixels. |
| [`8ee6aee31d`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/8ee6aee31d0e9e4e4fc6e420d06bb935f5d3fb2a) | fwlta | v4l2_codec2: recover from fetch errors and flush every request | **necessário**. Um erro passageiro ao buscar buffer parava o vídeo de vez, e o flush deixava pedidos sem resposta. |
| [`de0845903d`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/de0845903d1c903ba524c14b726b8ee224d0859f) | s-k-y.e | v4l2_codec2: Return encoded frames in blocks of their own size | **necessário**. Cada quadro codificado prendia um bloco de 2 MB ou mais. Com o cliente parado, o autor viu a memória crescer até o lmkd matar os aplicativos. |
| [`560ba62193`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/560ba621931fef17fd07379ac76bff0de1c9fe5b) | s-k-y.e | v4l2_codec2: Use 16 MB input buffers for 4K as well | **necessário**. Vídeo 4K usava 16 buffers de entrada de 64 MB, 1 GB do espaço de endereços do decodificador. |
| [`7ea1e5bca9`](https://github.com/samsung-sm8250-aosp-mainline/android_external_v4l2_codec2/commit/7ea1e5bca9cfb604d5455797f9b30c15d5d97683) | s-k-y.e | v4l2_codec2: Copy input blocks that are too small for the driver | **necessário**. O framework entrega blocos do tamanho do quadro nas miniaturas, e o driver recusa blocos menores que o pedido. |

## packages/apps/Aperture

Fork [`ed1e42c328`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_apps_Aperture/commit/ed1e42c328290da99a2e0465414436a6435bbec3), crDroid [`5d239ebf9b`](https://github.com/LineageOS/android_packages_apps_Aperture/commit/5d239ebf9b60cf9d00be4fdbbebbe987e82f8335), ancestral comum `767ab91bf6`. Só no fork: 5. Só no crDroid: 1.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`add7a73641`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_apps_Aperture/commit/add7a736413251d698b3d19c60d3a62e046deede) | s-k-y.e | Aperture: Allow intrinsic zoom ratios for independent cameras | **opcional**, grupo `camera-labels`. Usa os fatores de zoom do overlay para ordenar e nomear as lentes. |
| [`251f0871d8`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_apps_Aperture/commit/251f0871d8bcd4774815f6dd4b067b46038d1031) | s-k-y.e | Aperture: Prefer the configured 1x rear camera | **opcional**, grupo `camera-labels`. Abre na câmera traseira de 1x. |
| [`e201a200d7`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_apps_Aperture/commit/e201a200d755424e9bf434fb3da96c81a56d7904) | s-k-y.e | Aperture: Add the 8K video quality | **sem evidência, não portado**. Troca classes dentro de um `.aar` binário do CameraX para oferecer 8K. O HAL do r8q precisa antes provar o perfil 8KUHD com um arquivo gravado. |
| [`45d2b60606`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_apps_Aperture/commit/45d2b6060662cbae7a1d74a1619a7d4acfe78b29) | s-k-y.e | Aperture: Add open gate | **sem evidência, não portado**. Outro `.aar` binário alterado. Depende de confirmar no aparelho os tamanhos 4:3 que o HAL grava. |
| [`ed1e42c328`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_apps_Aperture/commit/ed1e42c328290da99a2e0465414436a6435bbec3) | s-k-y.e | Aperture: Add HDR photos | **sem evidência, não portado**. Só é útil se o HAL anunciar o modo de cena HDR e a foto resultante for mesmo uma fusão. Falta a foto. |

## packages/modules/ImsMedia

Fork [`e54c9e095f`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_modules_ImsMedia/commit/e54c9e095fe50b19922515fdd557c2379565a222), crDroid [`aa3e6c5f07`](https://github.com/LineageOS/android_packages_modules_ImsMedia/commit/aa3e6c5f070238cae1ec05d9997e6ac021a1e22e), ancestral comum `aa3e6c5f07`. Só no fork: 1. Só no crDroid: 0.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`e54c9e095f`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_modules_ImsMedia/commit/e54c9e095fe50b19922515fdd557c2379565a222) | fwlta | imsmedia: Buffer the call audio | **opcional**, grupo `ims`. Dá espera de até 20 ms à escrita do áudio da ligação e repõe silêncio depois de falha. Só use se a ligação VoLTE sair picotada. |

## packages/modules/ImsStack

Fork [`6593c29c5d`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_modules_ImsStack/commit/6593c29c5d9ef202dcc479f8885d2d0929c7f350), crDroid [`473390b941`](https://github.com/LineageOS/android_packages_modules_ImsStack/commit/473390b941c68e47feada8f0f59a52fe874b00a5), ancestral comum `473390b941`. Só no fork: 1. Só no crDroid: 0.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`6593c29c5d`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_modules_ImsStack/commit/6593c29c5d9ef202dcc479f8885d2d0929c7f350) | fwlta | Respect the VoLTE override in the carrier config | **opcional**, grupo `ims`. Faz o ImsStack respeitar persist.dbg.volte_avail_ovr, que a árvore comum já define como 1. |

## packages/services/Telecomm

Fork [`760811fc7d`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_services_Telecomm/commit/760811fc7d5cb78fb73b9a3a809750bd49b9511a), crDroid [`1d2ddee18a`](https://github.com/crdroidandroid/android_packages_services_Telecomm/commit/1d2ddee18a85938b9a6762062b4043a82e9f54fd), ancestral comum `d75099ec22`. Só no fork: 2. Só no crDroid: 13.

| Commit | Autor | Assunto | Decisão |
|---|---|---|---|
| [`b92415ffa9`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_services_Telecomm/commit/b92415ffa986e68d385079df9c1f74edf5bb8ea0) | fwlta | Telecom: release locked ringtone focus before requesting call focus | **sem evidência, não portado**. Muda a máquina de foco de áudio de todas as chamadas. Com o mesmo pedido ativo, passa a responder GRANTED sem consultar o AudioManager. Sem falha registrada neste port, fica fora. Teste: toque, rejeição, segunda chamada, viva-voz e Bluetooth. |
| [`760811fc7d`](https://github.com/samsung-sm8250-aosp-mainline/android_packages_services_Telecomm/commit/760811fc7d5cb78fb73b9a3a809750bd49b9511a) | fwlta | Telecom: allow another ringtone focus request after denial | **sem evidência, não portado**. Continuação do anterior. Só faz sentido com ele. |

## Correções próprias e reversões

Não vêm dos dez forks. As reversões devolvem o comportamento do Linux v7.4.

| Projeto | Patch | Origem | Motivo |
|---|---|---|---|
| kernel/mainline/sm8250 | `0001` | reverte [`1d292c39d2`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/1d292c39d22e1c9debf888391d3f3ef30270e825), [`1d4ab416a4`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/1d4ab416a403920c71286a965f547a19c151cd26) | O fork aceitava módulo com vermagic ou CRC de símbolo diferente. Um módulo de outra build carregava com layout errado. |
| kernel/mainline/sm8250 | `0002` | próprio | CONFIG_KSU tinha default y e nenhum fragmento do r8q o desligava, então toda build saía com root ativo. |
| kernel/mainline/sm8250 | `0003` | reverte [`f2a772e557`](https://gitlab.com/vanadium-oss/sm8250/mainline/linux/-/commit/f2a772e557413921c198681a501197773de87efb) | A tabela do fork ignorava o fusível da GPU: 680 MHz em toda unidade e tensões menores que as da Samsung. É overclock com undervolt. |
| kernel/mainline/sm8250 | `0004` | próprio | Nada no fork nem no Android parava a carga pela temperatura da bateria: eram 3 A com ela congelada ou a 55 °C. O temporizador de carga e o watchdog do chip também ficam desligados. |
| kernel/mainline/sm8250 | `0005` | próprio | O driver só limita a carga se o DTS descrever a bateria. Os valores são os da Samsung para este aparelho: para a 0 e a 50 °C, devagar abaixo de 15 e acima de 42 °C. |
| kernel/mainline/sm8250 | `0006` | próprio | Se faltasse memória ao criar o gadget USB, o patch do Android liberava o nome do driver duas vezes. É memória do kernel corrompida. |
| kernel/mainline/sm8250 | `0007` | próprio | Remover um gadget USB apagava o android0 do sistema mesmo quando o removido era outro, e chamava uma função que dorme com um spinlock preso. |
| kernel/mainline/sm8250 | `0008` | próprio | O port guardava o console da última execução em um lugar diferente do kernel da Samsung. Um recovery com o kernel dela não o achava e gravava por cima. Quando o aparelho trava sem panic, o console é a única prova. |
| kernel/mainline/sm8250 | `0009` | próprio | O pedido de reinício fica em um registrador do PMIC até alguém apagar. O kernel da Samsung grava um valor em todo reinício, este não. Se o bootloader não apagar sozinho, o aparelho volta ao recovery para sempre. |
| kernel/mainline/sm8250 | `0010` | próprio | O DTS não dizia como pedir o recovery ao bootloader, e o pedido se perdia. Quando o init do Android desiste, o aparelho reiniciava na mesma falha sem parar, e cada volta apagava o log da anterior. |
| kernel/mainline/sm8250 | `0011` | próprio | O governador da GPU passou a subir o relógio quando a carga passa de 50%. O autor mediu a cortina de notificações e nenhum jogo. Em jogo, um piso assim pode gastar mais e esquentar antes. A mudança só cria uma chave para comparar os dois sem outra build. |
| kernel/mainline/sm8250 | `0012` (grupo `sched-balance`) | CachyOS, [`c1a6b52614`](https://github.com/CachyOS/linux/commit/c1a6b52614e1d2dd22ea1dbc810c733879252d33) | **opcional**. O EEVDF deixa na fila tarefas que já dormiram, até o saldo delas zerar. O balanceador as contava como prontas e podia puxar trabalho de uma CPU que não tem nada a mais. |
| kernel/mainline/sm8250 | `0013` (grupo `sched-balance`) | CachyOS, [`1636609247`](https://github.com/CachyOS/linux/commit/16366092474ffd36b6a8c0fc46daca8ea65f89a7) | **opcional**. Compara dois grupos pelo número de tarefas prontas por núcleo quando eles têm tamanhos diferentes. No r8q os oito núcleos ficam em um só domínio, com um núcleo por grupo, então este ramo nunca roda. Entra porque o par foi pedido junto e sozinho o primeiro muda o que ele lê. |
| kernel/mainline/sm8250 | `0014` (grupo `sched-slice`) | CachyOS, [`f2b79b8927`](https://github.com/CachyOS/linux/commit/f2b79b8927ab0d62f69fa6b9cd8d21193b892d01) | **opcional**. O sched_setattr refazia a fatia e o peso da tarefa mesmo quando nada mudava. O Android repete essa chamada a cada troca de grupo e de prioridade. |
| kernel/mainline/sm8250 | `0015` (grupo `sched-pelt`) | próprio | **opcional**. Encurta a memória do PELT de 32 para 16 ou 8 ms, por sysctl. A ideia é de Vincent Donnefort e viveu no kernel do Android até o 6.12. A simulação deu resultado negativo: o toque fica mais rápido, mas a rolagem passa a perder quadros, porque a thread da interface é esquecida enquanto a de desenho roda. |
| kernel/mainline/sm8250 | `0016` (grupo `sched-bore`) | BORE, [`09d41733c4`](https://github.com/firelzrd/bore-scheduler/commit/09d41733c49af7eaa1709e4cff32166b8097af29) | **opcional**. BORE 7.0.6, do autor, para o 7.4-rc7. Dá vantagem a quem dorme muito e roda pouco, que é o perfil da interface e do áudio. Na simulação, contra uma thread ocupada do próprio app, os quadros atrasados do jogo caem de 79% para 5%. Contra outro grupo de CPU do Android não muda nada. A conta fica com o trabalho longo: ele cai de 28% para 11% da CPU contra quatro tarefas curtas. |
| kernel/mainline/sm8250 | `0017` (grupo `cpu-rampup`) | próprio | **opcional**. O EAS põe a interface em um núcleo lento e o schedutil demora 122 ms para levar um núcleo ocupado ao topo, o tempo de 15 quadros a 120 Hz. A rampa corta pela metade a distância até o topo a cada período sem pausa. Nasceu da medição, depois que encurtar o PELT piorou a rolagem. |
| kernel/mainline/sm8250 | `0018` (grupo `cpufreq-fast`) | próprio | **opcional**. O v7.4 desliga a troca rápida de frequência quando o DTS traz uma tabela de banda, e o do SM8250 traz. Pedir banda dorme, então cada troca acorda uma thread de tempo real. O patch troca a frequência na hora e manda o pedido de banda por um trabalho à parte. fast_switch=0 volta ao caminho antigo sem outra build. |
| kernel/mainline/sm8250 | `0019` (grupo `zram-lz4`) | CachyOS, [`617b472b31`](https://github.com/CachyOS/linux/commit/617b472b315e9176fc813957de5b672a520437a1) | **opcional**. Só mensagens de log. Abre a série de Sergey Senozhatsky, e os seguintes foram escritos sobre ela. |
| kernel/mainline/sm8250 | `0020` (grupo `zram-lz4`) | CachyOS, [`d6e6dc6726`](https://github.com/CachyOS/linux/commit/d6e6dc67268c73242efb97dce35d68cbab40af1b) | **opcional**. Conserta um vazamento quando o zram falha ao iniciar. |
| kernel/mainline/sm8250 | `0021` (grupo `zram-lz4`) | CachyOS, [`1a9a1c3af3`](https://github.com/CachyOS/linux/commit/1a9a1c3af30dadaebf5b0225d8e4c65db7861214) | **opcional**. Limpa o estado do writeback ao reiniciar o dispositivo. O r8q não usa writeback. |
| kernel/mainline/sm8250 | `0022` (grupo `zram-lz4`) | CachyOS, [`7b9eef8009`](https://github.com/CachyOS/linux/commit/7b9eef800940a5b1aa69ab850c6e0b488802dadb) | **opcional**. Toda leitura e toda escrita pegavam a trava da página duas vezes, a segunda só para anotar a hora do acesso. Vale para o LZ4 do r8q. |
| kernel/mainline/sm8250 | `0023` (grupo `zram-lz4`) | CachyOS, [`7bf5ed4513`](https://github.com/CachyOS/linux/commit/7bf5ed4513f93ac7c05fb08cd3c08dae41931681) | **opcional**. Tira um aviso que não vale mais. Sem ele o CFI e o panic_on_oops não ganham nem perdem nada. |
| kernel/mainline/sm8250 | `0024` (grupo `zram-lz4`) | CachyOS, [`0d4df8ba51`](https://github.com/CachyOS/linux/commit/0d4df8ba512e1b756da9722ce599cf20d73caaf7) | **opcional**. Economiza memória no zstd sem dicionário. O r8q usa LZ4, então aqui só mantém a série inteira. |
| kernel/mainline/sm8250 | `0025` (grupo `zram-lz4`) | CachyOS, [`21b0b9b299`](https://github.com/CachyOS/linux/commit/21b0b9b299ea15d82d5992560fa1a9c89d74ffe1) | **opcional**. Prepara o dicionário do LZ4HC uma vez só. O r8q usa LZ4 sem dicionário. |
| kernel/mainline/sm8250 | `0026` (grupo `zram-lz4`) | CachyOS, [`080baf4097`](https://github.com/CachyOS/linux/commit/080baf4097fc876fac0cdf315578e8c71716f944) | **opcional**. O LZ4 deixa de guardar um estado de leitura por CPU. Com isso duas leituras podem correr juntas, que é o que os patches seguintes aproveitam. |
| kernel/mainline/sm8250 | `0027` (grupo `zram-lz4`) | CachyOS, [`0c718928b6`](https://github.com/CachyOS/linux/commit/0c718928b646d711f7f795371dde25d0eafa65f1) | **opcional**. O mesmo do anterior, para o LZ4HC. O r8q não usa. |
| kernel/mainline/sm8250 | `0028` (grupo `zram-lz4`) | CachyOS, [`1d6f9adafd`](https://github.com/CachyOS/linux/commit/1d6f9adafd0401753de709f62445d45be4bdb60b) | **opcional**. Memória do zstd com dicionário. O r8q não usa. |
| kernel/mainline/sm8250 | `0029` (grupo `zram-lz4`) | CachyOS, [`e2f9eba1f0`](https://github.com/CachyOS/linux/commit/e2f9eba1f037cf52083d803f5ee608ef7ebef99b) | **opcional**. É o centro da série. Ler e escrever dividiam o mesmo estado por CPU, com um mutex. Se o kswapd fosse interrompido no meio de uma compressão, a interface que precisasse de uma página ficava parada até ele voltar a rodar. |
| kernel/mainline/sm8250 | `0030` (grupo `zram-lz4`) | CachyOS, [`0187bd1f53`](https://github.com/CachyOS/linux/commit/0187bd1f530d9bf4a524928568b5fe3ea61d267f) | **opcional**. Leituras em LZ4 deixam de esperar umas pelas outras. |
| kernel/mainline/sm8250 | `0031` (grupo `zram-lz4`) | CachyOS, [`f7a0cdd673`](https://github.com/CachyOS/linux/commit/f7a0cdd673511c3d5e12e5e29112839247de94cf) | **opcional**. Uma página comprimida que atravessa duas páginas físicas ainda pedia o estado só para ela. Agora usa um buffer próprio. O autor da medição viu esse caso em 23% das leituras em um Android com lzo-rle. |
| kernel/mainline/sm8250 | `0032` (grupo `zram-lz4`) | CachyOS, [`fce02b4c99`](https://github.com/CachyOS/linux/commit/fce02b4c997852a9a4784787f766172f45d6e4b4) | **opcional**. Divide o estado entre CPUs para zstd e deflate. O LZ4 já não precisa dele depois do anterior. |
| kernel/mainline/sm8250 | `0033` (grupo `zram-lz4`) | CachyOS, [`9006b04bb4`](https://github.com/CachyOS/linux/commit/9006b04bb4b08c39253c1f1a86fa54083fe4b9c0) | **opcional**. Um só contexto para recompressão. O r8q não recomprime. |
| kernel/mainline/sm8250 | `0034` (grupo `zram-lz4`) | CachyOS, [`5e8e015957`](https://github.com/CachyOS/linux/commit/5e8e0159573c51cc2c627fc2e8a70ad401b05d13) | **opcional**. Busca mais rápida no mapa do writeback. O r8q não usa writeback. |
| kernel/mainline/sm8250 | `0035` (grupo `zram-lz4`) | CachyOS, [`0fb9866775`](https://github.com/CachyOS/linux/commit/0fb9866775a94ffe7944428d3c55e35e4d75ea02) | **opcional**. Dicionários maiores que 64 KiB. O r8q não usa dicionário. |
| external/mesa | `0001` (grupo `shader-cache`) | próprio | O Mesa lê o cache do Android com um buffer de 64 KiB e não confere o tamanho devolvido. No modo multifile já corrigido no frameworks/native, um shader maior volta com o conteúdo do anterior. |
| device/samsung/r8q | `0001` | próprio | O init chamava enable_insecure_debugging() em todo boot: desligava a autorização do ADB, abria root e trocava o estado de boot informado pelo bootloader. |
| device/samsung/r8q | `0002` | próprio | Console root, adbd antes do /data e selogger ficavam ligados em toda build. Agora dependem de R8Q_LAB_BUILD=true. |
| device/samsung/r8q | `0003` | próprio | O kernel saía sem CFI, sem shadow call stack, sem FORTIFY e com KernelSU. O fragmento do Android pede CFI_CLANG, nome antigo que já não tem efeito no 7.4. |
| device/samsung/r8q | `0004` | próprio | Toda build se chamava eng.vanadium, com o mesmo número. Duas builds ficavam indistinguíveis, e esta não se distinguia da ROM original. |
| device/samsung/r8q | `0005` | próprio | O kernel só conhece pcie_aspm=off e force. O parâmetro não fazia nada e gastava 20 dos 512 caracteres que o bootloader repassa. |
| device/samsung/r8q | `0006` | próprio | Com pseudo-NMI, um BUG ou uma falha de CFI deixa a CPU sem interrupções: o sistema trava sem panic e o ramoops fica vazio. |
| device/samsung/r8q | `0007` | próprio | A hora da compilação entrava no kernel e nenhuma build se repetia. Exportar KBUILD_BUILD_TIMESTAMP não adianta: o soong_ui tira a variável do ambiente. |
| device/samsung/r8q | `0008` | próprio | O bloqueio de USB do crDroid não bloqueava nada. O HAL escreve em /proc/sys/kernel/deny_new_usb, que não existe neste kernel, e o framework ignora o erro. |
| device/samsung/r8q | `0009` | próprio | O serviço gravava a cópia da EFS do modem enquanto a recebia. Se o modem caísse no meio, a partição ficava metade nova e metade velha, e o log dizia que deu certo. |
| device/samsung/r8q | `0010` | próprio | Os dois IMEIs iam em claro para o logcat, que o ADB e qualquer app com READ_LOGS leem e que entra nos relatórios de erro. |
| device/samsung/r8q | `0011` | próprio | O HWC só abria /dev/dri/card1. Se o msm falhar depois de tirar a simpledrm e tentar de novo, ou se a simpledrm não registrar, a tela vira card0 e fica preta, com o ADB vivo. |
| device/samsung/r8q | `0012` | próprio | Com o patch de temperatura, o carregador registra uma fonte de despertar nova. Sem rótulo, o SystemSuspend não a lê e enche o log de negações. |
| device/samsung/r8q | `0013` | árvore original, [`df8a3f66cd`](https://gitlab.com/vanadium-oss/sm8250/samsung/r8q/Mainline/AOSP/android_device_samsung_r8q/-/commit/df8a3f66cd2c1dc8924de139a5b6ab63860c1d26), [`271546dc55`](https://gitlab.com/vanadium-oss/sm8250/samsung/r8q/Mainline/AOSP/android_device_samsung_r8q/-/commit/271546dc55d856f9a82fa4be8a08532e06558764) | **necessário**. Os amplificadores tocavam sem o firmware que protege o alto-falante, com o ganho de quem tem o firmware. O patch manda o som por ele, entrega a calibração de fábrica do próprio aparelho e liga o SoundBooster da Samsung só no alto-falante. |
| device/samsung/r8q | `0014` | próprio | O bootloader não inicia um kernel sem aplicar um overlay no DTB dele. O recovery do port dependia da partição dtbo. Quem voltasse para uma ROM com o kernel da Samsung devolvia o dtbo dela e perdia o recovery. |
| device/samsung/r8q | `0015` | próprio | A biblioteca da Samsung avisa a partir de threads próprias. Se o framework trocar de sessão nesse instante, o aviso pode cair em uma sessão já liberada e derrubar o serviço da digital, que não volta até reiniciar o aparelho. |
| device/samsung/r8q | `0016` | próprio | O contrato do AIDL manda recusar um token falso ou velho no pedido de fim do bloqueio. O serviço registrava o erro no log e liberava mesmo assim. |
| device/samsung/r8q | `0017` | próprio | O limite de tentativas da digital zerava a cada troca de usuário na tela de bloqueio, porque cada sessão começava com a própria contagem e o Android 17 deixa essa conta só com o HAL. A thread que espera os 30 s também usava a sessão depois de liberada. |
| device/samsung/r8q | `0018` | próprio | O port anuncia Wi-Fi Direct, mas sem HAL de Wi-Fi o framework procura uma interface p2p0 que nada cria. Agora ele usa o nome que o wpa_supplicant sabe criar sobre a wlan0. |
| device/samsung/r8q | `0019` | próprio | O port não tinha perfil de consumo, e o Android usava o genérico, em que o próprio AOSP avisa que todo valor está errado: bateria de 2 mAh e 0,1 mA para a tela no máximo. A tela de uso da bateria saía daí. |
| device/samsung/r8q | `0020` (grupo `shader-cache`) | próprio | O cache padrão guarda 2 MiB por app e descarta todo shader acima de 64 KiB. O multifile guarda 32 MiB. |
| device/samsung/r8q | `0021` (grupo `power-hints`) | próprio | O Power HAL padrão não reage a nada. Este pacote usa o libperfmgr com três dicas curtas no piso de utilização do app em primeiro plano: abrir app, toque e carregar jogo. É um experimento, sem medida no aparelho. |
| device/samsung/r8q | `0022` (grupo `blur`) | árvore original, [`527c5b37a1`](https://gitlab.com/vanadium-oss/sm8250/samsung/r8q/Mainline/AOSP/android_device_samsung_r8q/-/commit/527c5b37a15e238e689c494a071451c427b5edce) | **opcional**. Liga o desfoque atrás das janelas, que a árvore original desligava e em 31 de dezembro passou a ligar. O autor relata 10% de quadros perdidos na cortina com o desfoque e o piso da GPU, igual a antes sem os dois. Falta o piso sem o desfoque, que é o que este port usa. |
| device/samsung/r8q | `0023` (grupo `sched-hz1000`) | próprio | **opcional**. Em 300 Hz a fatia do escalonador só termina de 3,3 em 3,3 ms, 40% de um quadro a 120 Hz, e o BORE arredonda a fatia dele para isso. Em 1000 Hz ela fica em 2 ms. Custa 700 interrupções a mais por segundo em cada núcleo ocupado. |
| device/samsung/r8q | `0024` (grupo `cpu-rampup`) | próprio | **opcional**. Liga a rampa em 16 ms nos três clusters. Fica no arquivo de vendor porque a política SELinux não deixa o init do sistema escrever nos ajustes de CPU. Em carga leve o relógio médio sobe 27% na simulação, e isso gasta bateria. |
| device/mainline/common | `0001` | próprio | Um arquivo em /metadata ou androidboot.insecure_adb na cmdline desligava a autorização do ADB em qualquer build. |
| device/mainline/common | `0002` | próprio | O APEX de energia do AOSP traz junto um power.stats de exemplo, que sorteia o consumo do modem e da GPU. O Android confia nele e ajusta a estimativa do modem por esse número. |
| hardware/interfaces | `0002` | próprio | O Power HAL padrão não faz nada, mas declarava suporte a tudo: cada app abria uma sessão que o HAL nunca soltava, cada quadro virava uma chamada inútil e o modo de desempenho fixo dizia ter funcionado. Removê-lo não serve: sem IPower, o HintManagerService do Android 17 derruba o system_server. |
| packages/modules/Wifi | `0001` | próprio | O port não tem HAL de Wi-Fi, e a conexão e o hotspot se revezam na wlan0. O framework só avisava quem perde a interface quando há um HAL pronto. Depois do hotspot, o Wi-Fi aparecia ligado e não achava rede até alguém desligar e ligar. |
