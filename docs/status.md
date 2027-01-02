# Estado do port

**Situação em 2027-01-01**

**O que funciona de fato:** o kernel 7.4 compila sem avisos e passa em 99 verificações em máquina virtual. O produto `lineage_r8q` resolve no crDroid 13.2 para `user` e `userdebug`. Os 140 patches aplicam sem rejeição, sozinhos, por perfil e todos juntos, e a política SELinux compila. As imagens de boot, recovery e DTBO montadas para conferência passam em todas as regras.

**No primeiro aparelho, em 1/1/2027:** a ROM `reference` compilou inteira e instalou. O recovery roda com o kernel 7.4 e mostra tela, botões, USB, UFS e cartão SD. O Android foi tentado e voltou ao recovery, e a causa ainda não se sabe: uma reinicialização a mais apagou o log. O log do recovery mostrou dois defeitos: a bateria não era lida no recovery, e 4 MiB do hipervisor ficavam como RAM livre. Os dois estão corrigidos e confirmados no aparelho em 2/1/2027.

**O que impede o Android hoje:** em um SM-G781B vindo da One UI, o bootloader da Samsung abre sempre o recovery e não tenta o `boot`. A cada tentativa o logo aparece uma vez só. O que já foi conferido nele:

| Suspeita | O que se viu |
|---|---|
| `boot` mal gravado | o hash da partição é o do `boot.img` do ZIP |
| Verificação do `vbmeta` | desligada, as marcas valem 3 |
| Pedido de recovery na `misc` ou no PMIC | a `misc` está vazia e o registro 8f vale 0 |
| Reinício do nosso kernel | sair pelo Download Mode dá no mesmo |
| Volume para cima preso | o kernel não o vê apertado, e a configuração do pino é igual à da Samsung |
| Campo `reboot_recovery_cause` da `param` | `[BootChecker]RebootRecoveryWithKey`, também depois de um reinício sem tocar em botão. Não se sabe se é antigo |
| Campo `user_partition_flashed` da `param` | ligado. Não se sabe o que o bootloader faz com ele |

Com o OrangeFox acontece o mesmo. O próximo teste é o do [U-Boot antigo](ESTADO.md#próximo-passo-o-teste-do-u-boot). Não escreva na `param` à mão: o IMEI fica nela.

Os grupos de desempenho do kernel também compilam sem avisos e passam nas mesmas 99 verificações, um a um e todos juntos. O que eles mostraram na VM e o que foi recusado está em [RESEARCH-7.4.md](RESEARCH-7.4.md). Nenhum vem ligado.

**O que não existe:** um telefone em que o Android deste port tenha iniciado, e qualquer medida de desempenho no aparelho.

**O primeiro bloqueio** é o bootloader. O próximo teste e as saídas possíveis estão em [ESTADO.md](ESTADO.md).

## Como ler os rótulos

| Rótulo | Quer dizer |
| --- | --- |
| `verificado no código` | Alguém leu o caminho inteiro, com commit e linha |
| `compilado` | O compilador aceitou, com a configuração deste port |
| `testado no host` | Rodou no computador ou em máquina virtual |
| `testado no aparelho` | Rodou no r8q. Por enquanto, só o que o recovery usa |
| `falhou`, `bloqueado`, `não testado` | O que o nome diz |

O que o autor das árvores relata aparece sempre como relato, nunca como prova.

## As seis etapas

| Etapa | Estado | Evidência | O que falta |
| --- | --- | --- | --- |
| 1. Fontes | Pronta | Manifesto de 1284 projetos resolvido pelo Repo real, sem caminho repetido. Todo projeto que segue uma branch tem SHA fixo. O último, `prebuilts/kernel-build-tools`, foi fixado em 1º de janeiro na ponta da `main-kernel-2025`, que é de abril de 2026. A árvore inteira foi baixada em 1/1/2027 | Commits que saem da branch pedem o `fetch_pinned.py` |
| 2. Produto e kernel | `compilado` e `testado no host` | O grafo inteiro do Soong e o kernel, com o Clang da ROM. `.config` com 64 regras, 275 módulos do mesmo kernel, revisão de root, depuração e ABI | Nada |
| 3. Imagens | `compilado` | A ROM `reference` completa. Boot, recovery, DTBO, `super`, HALs e OTA passam nas ferramentas. O ZIP instalou com status 0 em um SM-G781B | Nada para o `reference`. Os outros perfis não foram compilados como ROM |
| 4. Boot | Recovery: `testado no aparelho`. Android: **bloqueado** | O recovery com Linux 7.4 liga em um SM-G781B. O bootloader não chega ao `boot` | [O próximo teste](ESTADO.md#próximo-passo-o-teste-do-u-boot) |
| 5. HALs e ROM | `verificado no código` | [Matriz](hal-matrix.md) com 32 linhas. Digital, energia, modem, Wi-Fi, USB e shaders com teste no host | Um aparelho |
| 6. Desempenho | `não testado` | [Seis perfis](performance.md#perfis), 20 grupos de kernel, medição curta e de meia hora, e [o que foi recusado](performance.md#rejeitados) | Um aparelho e um medidor de energia |

## Primeiro boot

Só vale com **todos** estes itens, no mesmo aparelho e na mesma build:

| Critério | Como conferir | Estado |
| --- | --- | --- |
| `sys.boot_completed` igual a 1 | Comando abaixo | `não testado` |
| SELinux em `Enforcing` | Comando abaixo | `não testado` |
| A tela inicial e a barra de notificações respondem ao toque | Abrir um app, voltar e baixar a barra | `não testado` |
| Senha criada, telefone travado e destravado com ela | À mão | `não testado` |
| Um arquivo gravado continua igual depois de reiniciar | Comando abaixo, antes e depois | `não testado` |
| Reinicia e volta sozinho | Botão de ligar | `não testado` |

```bash
adb shell 'getprop sys.boot_completed; getenforce; getprop ro.build.version.incremental'
```

```bash
adb shell 'f=/sdcard/Download/r8q-teste.bin; [ -e $f ] || dd if=/dev/urandom of=$f bs=1M count=64 2>/dev/null; sha256sum $f'
```

Este marco diz que a ROM liga. Não diz que ela serve para o dia a dia.

## Antes de usar todo dia

Metas do projeto, nenhuma cumprida: 10 boots frios, 10 reinícios, 50 ciclos de suspensão, 8 horas parado e 24 horas de uso misto, sem panic, reinício inesperado, corrupção nem perda de rede que não volte.

E cada função no aparelho: câmera por lente, áudio, vídeo, Wi-Fi, dados, ligação, SMS, VoLTE, GNSS, NFC, digital, sensores, cartão SD, USB, alarme, Bluetooth, carga com a tela ligada e apagada, e recovery. DisplayPort e carga sem fio ficam à parte: o autor os marca como não testados.

**Não ligue para números de emergência como teste.**

## Unidades testadas

| Apelido | Modelo | Revisão da placa | Painel | Touch | NFC | Chips | Firmware | Resultado |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| nenhuma | | | | | | | | |

Use um apelido, como `r8q-a`. Nunca escreva número de série nem IMEI. No Android ou no recovery do port, como root:

```bash
adb shell 'getprop ro.boot.em.model; getprop ro.boot.bootloader; getprop persist.radio.multisim.config; dmesg | grep -E "board_rev|androidboot.revision|lcd_id|fts5cu56a|7650|NCI controller|S3FWRN5 controller"'
```

SM-G780G e SM-G781 são testes separados: mudam o NFC e a rede. O que passar em um não vale para o outro. SM-G780F (`r8s`, Exynos) é incompatível.

## Fontes

O manifesto da Vanadium tem 43 projetos. Destes, 33 não existem no crDroid e entram com SHA fixo. Os outros dez trocariam projetos da ROM por forks. Aqui fica a versão do crDroid, e o que fazia falta virou patch. Nenhum projeto da ROM é removido.

O crDroid só lê `crdroid.dependencies` e ignora o `lineage.dependencies` desta árvore. Por isso o manifesto traz tudo, e `breakfast` não baixa nada por conta própria.

As revisões de todos os projetos estão em [r8q-sources.json](../research/r8q-sources.json) e no [manifesto congelado](../manifests/lock). As que recebem patches:

| Projeto | Branch | Commit | Patches |
| --- | --- | --- | --- |
| `kernel/mainline/sm8250` | `vanadium/mainline` | `a7ffdddc4caa` | 70 |
| `external/mesa` | `lineage-24.0` | `f3ac9f68abcf` | 1 |
| `frameworks/native` | `17.0` | `f69b270f8e79` | 1 |
| `device/samsung/r8q` | `lineage-24.0` | `2f296a475d85` | 34 |
| `device/mainline/common` | `lineage-24.0` | `67bd25b12884` | 2 |
| `external/v4l2_codec2` | `lineage-24.0` | `6685af1c6546` | 24 |
| `hardware/interfaces` | `17.0` | `a10a565d478b` | 2 |
| `frameworks/base` | `17.0` | `f900f4b55106` | 1 |
| `packages/modules/Wifi` | `17.0` | `2302cc2649bd` | 1 |
| `packages/apps/Aperture` | `lineage-24.0` | `5d239ebf9b60` | 2 |
| `packages/modules/ImsMedia` | `lineage-24.0` | `aa3e6c5f0702` | 1 |
| `packages/modules/ImsStack` | `lineage-24.0` | `473390b941c6` | 1 |

| Referência | Valor |
| --- | --- |
| ROM | crDroid 13.2 não oficial, Android 17, `cp2a`, correção de segurança de 2026-12-01 |
| Manifesto da ROM | `crdroidandroid/android`, `17.0`, `3d547d96cac1` |
| `vendor/lineage` | `crdroidandroid/android_vendor_crdroid`, `17.0`, `22883d9e967b` |
| Tag do AOSP | `android-17.0.0_r1` |
| Kernel | v7.4 (`87b69755cfd3`) mais 385 commits do fork mais 11 daqui. Os grupos opcionais somam outros 54 |
| Firmware | `android_vendor_samsung_r8q-firmware`, `649a30788f4d`. Não vai para este repositório |

O que cada patch faz, de onde veio e como desfazer está em [PORTS.md](../research/PORTS.md).

### O que mudou desde o recorte

Esta branch parte da `r8q-7.4-bringup` e leva dez projetos às versões de 31 de dezembro. **Use esta para o primeiro boot.** No recorte, se o chip de Wi-Fi perde a conexão com o processador durante a suspensão, o kernel pode cair. O autor relata essa queda e testou a correção em um S20 FE. O recorte fica como ponto conhecido para comparar e para bisect.

| Projeto | O que entrou |
| --- | --- |
| `kernel/mainline/sm8250` | [Doze commits](kernel-7.4.md#o-que-entrou-em-31-de-dezembro): queda do Wi-Fi, fone USB-C, piso da GPU e alto-falantes |
| `device/samsung/r8q` | [Escalonador do disco](performance.md#o-disco) e vizinhos de rede mantidos na troca de banda. A proteção dos alto-falantes entrou como patch |
| `vendor/samsung/r8q-firmware` | [Os cinco arquivos dos alto-falantes](../research/FIRMWARE.md) |
| `build/make`, `build/soong` e `vendor/lineage` | Andam juntos. Trocar só um deles quebra a build |
| `frameworks/base`, `Launcher3`, `hardware/mainline/common` e o manifesto da ROM | Correções pequenas, e o `dtbtool` como projeto novo |

O que ficou de fora:

| O que | Por quê |
| --- | --- |
| Dolby Atmos, `80ed43e5c2e1`, `ecea01cc98bc` e `59f623eba97f` do aparelho | São 21 arquivos fechados em um processo de 32 bits, que trocam o aplicativo de efeitos do sistema. O autor não testou com Bluetooth |
| WebView sem a parte de 32 bits, `a84f211c3478` do aparelho | Poupa 84 MB, mas só com o fork do WebView da Vanadium. Aqui fica o da ROM |

O desfoque, `527c5b37a15e`, virou [grupo opcional](performance.md#o-desfoque).

`build/make`, `build/soong` e `vendor/lineage` tiveram o histórico reescrito, então os commits do recorte podem sumir do GitHub algum dia. O [check_remotes.py](../tools/check_remotes.py) avisa se isso acontecer.

## Ambiente desta rodada

| Item | Valor |
| --- | --- |
| Máquina | Contêiner Ubuntu 24.04, 4 núcleos, 15 GB de RAM, 15 GB livres |
| Compiladores | clang e LLD 22.1.8, rustc 1.93.1, bindgen 0.72.1, pahole 1.25, binutils 2.42. Também os da ROM: `clang-r596125` e Rust 1.93.1, do Google. Parte das medidas é do `clang-r584948`, o padrão do Soong, e o texto diz quando. GCC 13.3 só para os programas de teste |
| Testes | QEMU 8.2.2, dtc 1.7.0, dtschema 2026.12, checkpolicy 33, Python 3.13 |
| Aparelho | Nenhum |
| Repositório | Cópia sem links privados de sessão. Os [SHAs mudaram](../research/publication-map.csv) em relação ao original |
| Servidores bloqueados | `git.codelinaro.org`, `source.android.com`, `docs.kernel.org`, `ci.android.com`, `gitlab.freedesktop.org` |

## O que rodou

| Conferência | Resultado | Para repetir |
| --- | --- | --- |
| Testes sem rede | 279 testes, 0 falhas | `tests/run.py` |
| Produto, com e sem os 27 grupos | Aprovado em `user` e `userdebug` | `tests/product/run.py` |
| Kernel do port na VM | 99 verificações, 0 falhas | `tests/vm/run_vm.py` |
| O mesmo com KASAN, lockdep, kmemleak e falta de memória | 99 verificações, 0 falhas | `tests/vm/run_vm.py`, com `debug.config` |
| Grupos de desempenho, um a um, todos juntos e com KASAN | 0 falhas. [Até onde cada um chegou](../research/results/README.md) | `tools/build_kernel.sh`, etapas `vm` e `debug` |
| Kernel do fork, sem os patches | 95 verificações, **30 falhas** | O mesmo |
| KUnit | 1870 testes, 1862 passam, 8 pulados. Igual ao v7.4 | [kernel-7.4.md](kernel-7.4.md#como-repetir) |
| DTS contra os schemas, `W=1`, `checkpatch` | Nenhum aviso novo vindo dos patches daqui | [kernel-7.4.md](kernel-7.4.md#avisos-novos-e-antigos) |
| Tipo das funções chamadas por ponteiro no kernel, para o CFI | 3.605 arquivos C, nenhum aviso | [kernel-7.4.md](kernel-7.4.md#como-repetir) |
| Duas builds limpas do kernel | Iguais, fora o identificador de build | `tools/compare_builds.py` |
| Java e Kotlin que os patches mudam | Nenhum erro novo contra o framework do Android 17. No app de câmera só a sintaxe, porque falta aqui o CameraX | `javac` e `kotlinc` com o [android-all 17](https://repo1.maven.org/maven2/org/robolectric/android-all/), antes e depois do patch |
| Política SELinux, cinco variantes | Compila. Os dois controles negativos falham, como devem | `tools/check_sepolicy.py` |
| Imagens de conferência | 0 falhas, 0 avisos | `tools/check_boot.py`, `tools/check_modules.py` |
| OTA sintética | 0 falhas, e o aviso de que não é assinada | `tests/ota/make_ota.py`, `tools/check_ota.py` |
| Digital | 22 verificações com ASan e 22 com TSan, 0 falhas. O original falha em 7 | `tests/fingerprint/run.sh` |
| Modem, Wi-Fi, energia e shaders | 0 falhas, e o original falha em cada um | `run.sh` em `tests/sahara`, `tests/wifi`, `tests/power_hal` e `tests/shader_cache` |
| Dicas de energia | 20 verificações, 0 falhas | `tests/power_hints/run.sh` |
| Piso de carga da GPU | A conta do kernel, com os degraus de cada classe de chip, 0 falhas | `tests/gpu_governor/run.sh` |

## O que não rodou

| Suíte | Motivo |
| --- | --- |
| Soong (`m nothing`) e build da ROM | `bloqueado`: disco e RAM. O que deu para adiantar: li os 17.204 `Android.bp` dos 1.283 projetos. Nenhum módulo do port tem nome repetido, e nenhum depende de algo que não existe |
| `checkvintf` na imagem final | `bloqueado`. Fora da build, as declarações cabem na matriz 202604 |
| Teste de rótulos Treble e rótulos dos APEX | `bloqueado`: rodam dentro da build |
| VTS | `não testado`. Os módulos estão na [matriz](hal-matrix.md#suítes-vts) |
| CTS | `não testado`. Os módulos de segurança, permissões, mídia e câmera são os que mais dizem aqui. O port **não é** certificado |
| Workflows no GitHub | O que rodou depois do envio está na descrição do PR |
| Tudo que depende do aparelho | `não testado` |

## Checagens que a árvore desliga

| Variável | Incompatibilidade real | Efeito |
| --- | --- | --- |
| `PRODUCT_OTA_ENFORCE_VINTF_KERNEL_REQUIREMENTS` | A matriz 202604 pede o kernel 6.18 e não conhece o 7.4. Da lista mais rígida, 12 de 260 opções não são atendidas: `FW_CACHE` e onze nomes que não existem mais | A build não recusa o kernel. No aparelho nada muda |
| `PRODUCT_CHECK_PREBUILT_MAX_PAGE_SIZE` | Quatro bibliotecas fechadas da Samsung só estão alinhadas a 4 KiB: `gatekeeper.mdfpp`, `libQSEEComAPI`, `libbauthserver` e `libbauthtzcommon` | Nenhum com páginas de 4 KiB, as deste kernel. Um kernel de 16 KiB não as carregaria |
| AVB, que nem é configurado | Nenhuma conhecida. A árvore não assina imagem nenhuma | Ninguém confere `boot`, `dtbo` nem `super`. [O risco](recovery.md#a-assinatura-da-build) |

## O que você vai estranhar

São escolhas deste port, não defeitos:

- **O alto-falante fica mudo se o firmware dele não carregar.** Sem esse firmware nada impede a bobina de queimar, então o port prefere não tocar. [O que conferir](hal-matrix.md#áudio).
- **A carga fica mais lenta no frio e no calor**, e para acima de 50 °C ou abaixo de 0 °C. [Os limites](kernel-7.4.md#o-que-muda-na-carga-da-bateria).
- **Um boot que falha pede o recovery** em vez de reiniciar para sempre. Ainda não sei se o bootloader da Samsung obedece.
- **O ADB pede autorização** desde o primeiro boot. Root por ADB só existe na `userdebug`, e depois de ligado nas opções do desenvolvedor.
- **Os dados ficam sem criptografia**, como na árvore original. [O que isso expõe](recovery.md#o-que-você-pode-perder).
- **O kernel inicia sempre no mesmo endereço**, porque o bootloader não entrega a semente do KASLR.
