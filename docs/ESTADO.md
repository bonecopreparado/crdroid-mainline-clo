# Estado atual e como continuar

Escrito em 2 de janeiro de 2027. Comece por aqui se você chegou agora ou ficou um tempo fora.

## Em um minuto

- **A ROM compila inteira** e passa em todas as conferências.
- **O Linux 7.4 liga no aparelho**, pelo recovery, em um SM-G781B.
- **O Android ainda não ligou.** O bootloader da Samsung abre sempre o recovery e parece nem tentar a partição `boot`.
- **O próximo passo é um teste com o U-Boot antigo do projeto**, que diz se o bootloader usa a partição `boot`. Está [mais abaixo](#próximo-passo-o-teste-do-u-boot).
- **Não há ROM para usar no dia a dia, nem medida de desempenho no aparelho.**

## O que já foi provado

| O quê | Onde | Resultado |
| --- | --- | --- |
| ROM `reference` inteira | máquina de 64 núcleos | compila em cerca de 35 minutos depois do grafo pronto |
| Kernel, módulos, `boot`, `recovery`, `super`, política e OTA da ROM | `build_rom.sh check` | aprovados, com 32 de 32 HALs |
| Instalação do ZIP | SM-G781B | terminou com status 0, e o hash do `boot` gravado é o do ZIP |
| Recovery com Linux 7.4 | SM-G781B | tela, botões, USB, ADB, UFS e cartão SD funcionam |
| Bateria no recovery | SM-G781B | lida, depois da correção: carga, tensão e temperatura |
| 4 MiB do hipervisor | SM-G781B | reservados, depois da correção |
| Kernel de controle com o Clang da ROM, `r596125` | máquina virtual | 99 verificações do boot, 26 da CPU e 14 da memória, sem falha |
| Perfil `extreme-burst` com o mesmo Clang | máquina virtual | 99, 45 e 14, sem falha |

**O que ninguém testou no aparelho:** Android, GPU, Wi-Fi, Bluetooth, modem, som, câmera, digital, NFC, suspensão, carga longa e qualquer perfil `extreme`.

## O problema aberto

Em um SM-G781B que veio direto da One UI, todo reinício termina no recovery. Em vídeo, o logo da Samsung aparece **uma vez só**. Se o Android tivesse tentado e caído, apareceria duas.

### O que já foi descartado

| Suspeita | Por que não parece ser |
| --- | --- |
| `boot` mal gravado | o hash da partição é igual ao do arquivo no ZIP |
| Verificação do `vbmeta` | as marcas valem 3: as duas verificações estão desligadas |
| Pedido de recovery na `misc` | vazia, e o recovery registra `reason is []` |
| Pedido no PMIC | o registro 8f vale 0 |
| Jeito de o nosso kernel reiniciar | sair pelo Download Mode dá no mesmo, e com o OrangeFox também |
| Defeito só do nosso recovery | com o OrangeFox acontece igual, segundo quem testa |
| Volume para cima preso | o kernel não o vê apertado, e o pino está configurado como na Samsung |
| `[BootChecker]RebootRecoveryWithKey`, na `param` | o texto não mudou depois de um reinício. Provavelmente é antigo |

### O que ainda pode ser

1. **O bootloader não aceita o nosso `boot`.** O projeto original iniciava por U-Boot e GRUB até 30/12/2026. Nesse dia passou a iniciar direto pelo bootloader da Samsung, e é essa versão que usamos. Os autores dizem que o Android ligou assim, mas com imagens **montadas à mão**, e avisam que a ROM compilada inteira não tinha sido testada.
2. **Algo gravado no aparelho** manda para o recovery. O campo `user_partition_flashed` da `param` está ligado, e não se sabe o que o bootloader faz com ele.
3. **Mania conhecida do aparelho.** Quem usa AOSP no S20 FE conta que voltar para o recovery é comum. **Ainda falta saber o que se faz nessas ROMs para o sistema ligar.** Se houver um truque, teste o mesmo aqui primeiro.

## Próximo passo: o teste do U-Boot

Grava o U-Boot antigo na partição `boot`. **Ele não liga o Android**: só queremos ver se aparece algo na tela.

### Preparar os arquivos

No Linux, o U-Boot sai do histórico do projeto original:

```bash
git clone https://gitlab.com/vanadium-oss/sm8250/samsung/r8q/Mainline/AOSP/android_device_samsung_r8q r8q-original
```

```bash
mkdir -p uboot && git -C r8q-original show 7d95b0c:prebuilts/u-boot-sm8250-samsung-r8q.img > uboot/boot.img && sha256sum uboot/boot.img
```

O hash tem que ser `2ed4e47556ca922697f1135a94d069270851df885de26eb8e3a45dc06bf8dff6`. Empacote para o Odin:

```bash
tar --format=ustar -C uboot -cf uboot-teste.tar boot.img
```

Faça também o arquivo de volta, com o `boot.img` **de dentro do ZIP da ROM instalada**:

```bash
mkdir -p romcheck && unzip -o crDroidAndroid-17.0-*-r8q-v13.2.zip boot.img -d romcheck && tar --format=ustar -C romcheck -cf boot-rom.tar boot.img
```

### No aparelho

1. Confirme que existe a [cópia do EFS](recovery.md#5-faça-as-cópias-privadas) e o firmware oficial do modelo.
2. Odin, campo **AP**, `uboot-teste.tar`. Nada nos outros campos. Em Options, desligue **Auto Reboot**.
3. Depois do PASS, **tire o cabo**. Segure volume para baixo e ligar até a tela apagar, e solte. Não toque no volume para cima.
4. Filme. Não escolha nada no menu, principalmente **USB mass storage**: ele mostra todas as partições ao PC, e o Windows pode oferecer para formatá-las.
5. Volte ao Download Mode e grave `boot-rom.tar` no AP.

| O que aparecer | O que significa | O que fazer |
| --- | --- | --- |
| Texto ou menu do U-Boot | O bootloader usa o `boot`, mas não aceita o nosso | Comparar as duas imagens, ou voltar ao U-Boot com GRUB |
| Recovery direto | Ele não usa o `boot`. O GRUB não resolveria | Ler o log do bootloader e, depois, refazer a partir da One UI |
| Tela preta parada | Pode ter iniciado sem imagem | Guardar o vídeo e repetir uma vez |

## Se o U-Boot não aparecer

### 1. Ler o log do bootloader

O recovery de laboratório dá root e tenta ler o log que o bootloader deixa na memória. **Não se sabe se a Samsung escreve nele.** Em uma máquina com a ROM sincronizada:

```bash
R8Q_VARIANT=lab R8Q_PROFILE=reference tools/build_rom.sh ~/android-r8q patch product images
```

```bash
tools/check_boot.py --lab --boot ~/android-r8q/out/target/product/r8q/boot.img --recovery ~/android-r8q/out/target/product/r8q/recovery.img --dtbo ~/android-r8q/out/target/product/r8q/dtbo.img --load ~/android-r8q/device/samsung/r8q/configs/modprobe/modules.load.basic
```

Se aprovar, grave **só o `recovery.img`**, pelo Odin. O `boot.img` do laboratório não combina com os módulos da ROM instalada. Com o aparelho no recovery:

```bash
adb push tools/why_recovery.sh /tmp/ && adb shell sh /tmp/why_recovery.sh > why.txt
```

O script só lê e esconde os números de série. Leia o arquivo antes de enviar. **Com esse recovery, qualquer PC ligado ao cabo tem root:** troque depois do teste.

### 2. Refazer a partir da One UI

É o caminho mais demorado, e apaga tudo. No primeiro aparelho, `vbmeta` e recovery foram gravados juntos, e a ordem do LineageOS é outra:

1. Grave o firmware oficial completo do modelo exato e deixe a One UI ligar uma vez.
2. Grave só o `vbmeta`. Aceite o pedido de apagar os dados e deixe a One UI ligar de novo.
3. Grave o recovery, formate os dados e instale o ZIP.

Os detalhes e os cuidados estão em [recovery.md](recovery.md#4-desbloqueie-e-instale-um-recovery).

## Se for preciso voltar ao GRUB

O desenho antigo está no commit `3173f12^` do `android_device_samsung_r8q`. Nele, `boot` leva o U-Boot, e `cache` vira a partição de onde o GRUB carrega kernel e ramdisks, com cabeçalho versão 4. Para trazer de volta:

1. Parta de `3173f12`, que removeu `espimage.mk`, `grub.cfg`, o U-Boot pronto e a parte do instalador.
2. Refaça os patches do aparelho que dependem do cabeçalho versão 2: o overlay dentro do recovery e a conferência do `boot`.
3. Adapte `check_boot.py` e `check_ota.py`, que hoje reprovariam esse formato.

**Não copie sem pensar o commit `eeeebb3`,** de 31/12. Ele troca o `boot` para a versão 3 e renomeia a partição `logdump` na tabela do aparelho. O motivo dos autores não é este defeito, e um erro ali pode deixar o aparelho sem iniciar.

## Compilar de novo

O guia completo é [COMPILAR-NA-MINHA-MAQUINA.md](COMPILAR-NA-MINHA-MAQUINA.md). O resumo, em Ubuntu 24.04 com 64 GB de RAM e 400 GB livres:

```bash
git clone -b perf/7.4-integration https://github.com/bonecopreparado/crdroid-mainline-clo && cd crdroid-mainline-clo
```

```bash
tools/doctor.sh ~/android-r8q rom
```

O `doctor` lista os pacotes que faltam. Depois:

```bash
R8Q_PROFILE=reference tools/build_rom.sh ~/android-r8q
```

Use sempre o **`reference`** até o Android ligar. Os perfis `extreme` só fazem sentido comparados com ele.

| Se acontecer | Faça |
| --- | --- |
| `not a valid SHA1` no sync | `tools/fetch_pinned.py ~/android-r8q`, e repita do `sync` |
| Parou em outra etapa | corrija e rode de novo a partir dela: `tools/build_rom.sh ~/android-r8q images rom check report` |
| `out não foi criada por este script` | mova a pasta `out` para outro lugar |
| Aviso do `nsjail` ou do `libclang` | ignore: a build escolhe sozinha outro caminho |

A ROM sai em `out/target/product/r8q`. Ela usa a **chave de teste pública** e leva arquivos da Samsung sem licença de redistribuição: **não distribua**.

## Cuidados que valem sempre

- **Guarde o EFS antes de tudo**, e nunca envie a cópia. IMEI e calibração são únicos, e o firmware oficial não os traz de volta.
- **Não edite a partição `param`.** O IMEI fica nela, ao lado dos campos suspeitos.
- **Nunca grave** `efs`, `sec_efs`, `persist` nem modem.
- **Não trave o bootloader** com imagem não oficial no aparelho.
- **Não deixe carregando no recovery** sem alguém por perto.
- **Não serve** para SM-G780F, que é Exynos, nem foi analisado para SM-G781U, V e W.
- Antes de postar um log, procure número de série, IMEI, MAC e nome de rede.

## O que falta fazer

Em ordem:

1. Descobrir o truque das outras AOSP e fazer o teste do U-Boot.
2. Fazer o Android ligar com o perfil `reference`.
3. Trazer as correções que os autores publicaram depois de 31/12. A mais importante limita a carga pela temperatura: no kernel, `cfbb6d01`, `d5c4f33b`, `9f6bec62` e `5a1855f1`.
4. Preencher a tabela de [status.md](status.md) com cada função testada.
5. Medir o controle, e só então compilar `extreme-sustained` e `extreme-burst`.
6. Refazer `extreme-sustained` e ThinLTO com o Clang `r596125`. Eles só foram medidos com o `r584948`.

## Onde está cada coisa

| O quê | Onde |
| --- | --- |
| Trabalho atual | branch `perf/7.4-integration`, no PR 1, ainda em rascunho |
| Controle, sem os grupos de desempenho | branch `main`. **Não tem** as correções achadas no aparelho |
| Patches, com motivo, teste e como desfazer | [series.json](../patches/series.json) |
| Fontes fixadas | [manifests/lock](../manifests/lock) |
| Estado de cada função | [status.md](status.md) |
| Diagnóstico | [diagnosis.md](diagnosis.md) |

## Para continuar com o Claude

Abra uma sessão no Claude Code com este repositório e cole isto, trocando a última linha:

```text
Leia docs/ESTADO.md, docs/status.md e docs/recovery.md na branch perf/7.4-integration antes de
responder. O Android ainda não liga: o bootloader abre sempre o recovery. Não repita as suspeitas
já descartadas. Não mexa em EFS, param, tabela de partições ou modem, não publique builds nem dados
do aparelho, e diga o que é fato e o que é hipótese. Commits novos vão por cima, sem reescrever o
histórico público.
O que aconteceu desde então: <resultado do teste do U-Boot, e o truque das outras AOSP>
```
