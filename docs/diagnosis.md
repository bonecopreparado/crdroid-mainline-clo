# Diagnóstico

Comece pela última etapa que você consegue provar, não pelo sintoma. Uma tela preta pode ser o bootloader, o kernel, o painel ou o Android, e cada um deixa um rastro diferente.

**Situação em 2026-12-31.** As mensagens citadas aqui existem no código do kernel e do Android deste port. **Nenhuma foi vista em um aparelho ainda.** O que já foi excluído no computador está marcado.

## O comportamento já separa metade dos casos

| O que o aparelho faz | O que isso indica | Por quê |
|---|---|---|
| Fica parado cerca de 30 segundos e reinicia | Panic do kernel | A cmdline tem `panic=30`. Um panic também deixa registro |
| Vai sozinho para o recovery | O `init` desistiu | A cmdline manda o `init` pedir o recovery em um erro fatal, e o patch 0010 do kernel leva o pedido ao bootloader. O log diz `InitFatalReboot` |
| Reinicia na hora, sem pausa | Watchdog, TrustZone ou o bootloader recusou a imagem | Nenhum deles passa pelo panic |
| Fica parado para sempre | Trava sem panic | Só a variante de laboratório tem detector de travamento |

Não se sabe se o bootloader da Samsung obedece ao pedido de recovery. O valor e o registrador são os que o kernel dela usa. Se ele ignorar, um erro do `init` aparece como reinícios seguidos, sem os 30 segundos de pausa.

## O log que sobrevive ao reinício

1 MiB de RAM fica fora do alcance do sistema e pode atravessar um reinício. No boot seguinte ele aparece em `/sys/fs/pstore`:

| Arquivo | Conteúdo | Lido por |
|---|---|---|
| `dmesg-ramoops-0` | O fim do log de um panic | Port e recovery com o kernel da Samsung |
| `console-ramoops-0` | Os últimos 256 KiB que o kernel escreveu, com ou sem panic | Os dois |
| `pmsg-ramoops-0` | As últimas linhas do `logcat` | Só o port |

**Cada início apaga o console da vez anterior.** Depois de uma falha, vá direto ao recovery e colete. Se o Android tentar iniciar mais uma vez, a prova some.

Na VM isso funciona: o kernel cai, a memória é lida com o mapa da Samsung e o port a lê no boot seguinte. **Não se sabe se a RAM do aparelho sobrevive à passagem pelo bootloader.** Descubra antes de precisar, no recovery que você já tem. Deixe uma marca no log do kernel:

```bash
adb shell 'echo "<2>r8q-marca-1" > /dev/kmsg'
```

Reinicie no próprio recovery:

```bash
adb reboot recovery
```

Procure a marca:

```bash
adb shell 'ls -l /sys/fs/pstore; grep -c r8q-marca-1 /sys/fs/pstore/console-ramoops-0'
```

Repita com outra marca, reiniciando com volume para baixo e ligar. É o caminho de uma trava. Se a pasta estiver vazia, o recovery pode não ter montado o pstore:

```bash
adb shell mount -t pstore pstore /sys/fs/pstore
```

## Colete

Com o Android ligado e o ADB autorizado, ou no recovery:

```bash
tools/collect_logs.py --out logs --alias r8q-a
```

Para acompanhar uma falha enquanto ela acontece:

```bash
tools/collect_logs.py --out logs --alias r8q-a --follow 180
```

- A ferramenta só lê, não usa root e pede confirmação do aparelho. O que o Android negar fica anotado como negado.
- Ela mascara IMEI, IMSI, telefone, número de série, MAC, coordenadas e credenciais **antes** de gravar. O filtro não reconhece nomes de pessoas nem de redes. Leia antes de enviar.
- Nada vai para a internet, e a pasta `logs/` está fora do Git.

**Uma build diária não tem ADB antes de você autorizar na tela.** Se o primeiro boot não chega à interface, use o pstore. Se a RAM não sobrevive, resta a [variante de laboratório](#a-variante-de-laboratório).

### Guarde os símbolos da build

Sem o `vmlinux` exato, uma pilha é só uma lista de números. O [build_rom.sh](../tools/build_rom.sh) o guarda em `relatorios/<build>-<variante>-<perfil>/privado`. Para traduzir a pilha de um log, com o LLVM no `PATH`:

```bash
LLVM=1 kernel/mainline/sm8250/scripts/decode_stacktrace.sh "$OUT/obj/KERNEL_OBJ/vmlinux" auto "$OUT/obj/KERNEL_OBJ" < logs/PASTA/pstore.txt
```

Confira antes se `Linux version` no log é o da build. Para um tombstone do Android, use `stack` depois do `lunch`, com os símbolos em `$OUT/symbols`.

## 1. Reinicia antes de o USB aparecer

**Já excluído no computador**, se a imagem passou no `check_boot.py`: cabeçalho v2, tamanhos, endereços, cmdline, IDs, símbolos, overlay e memória do firmware.

O teste que mais separa: antes de iniciar o port, deixe uma marca no recovery como na seção acima. Quando falhar, volte ao recovery e leia o console.

| No console | Conclusão | Próximo passo |
|---|---|---|
| A marca do recovery | O kernel do port não iniciou, ou caiu antes de abrir o ramoops, no primeiro segundo | Bootloader ou overlay. Confira o hash do `boot` e do `dtbo` gravados com os do ZIP |
| `Linux version 7.4.0-r8q-crdroid+` | O kernel iniciou | Vá para a seção 2, na última linha do log |
| Nada | A RAM não sobreviveu | Não conclui nada. Repita com a build de laboratório |

Um log que para de repente, sem panic, perto da inicialização da GPU aponta para o `a650_zap`. Segundo o comentário do autor no DTS, carregá-lo no endereço do DTB faz o TrustZone reiniciar o aparelho. Quem evita isso é `r8q_zap_dyn=1` em `modules.options`. Confira se o arquivo está no ramdisk.

## 2. O kernel inicia e reinicia

Leia o log de cima para baixo e pare na **primeira** anomalia. As seguintes costumam ser consequência.

| Procure | Significa | Verificação |
|---|---|---|
| `Unable to handle kernel`, `kernel BUG at` | Defeito no kernel | Traduza a pilha. É um candidato a bisect |
| `CFI failure at` | Uma função foi chamada com o tipo errado. Este port liga essa proteção, e a árvore original não | Anote a linha inteira: ela diz quem chamou e quem foi chamado. A [variante de laboratório](#a-variante-de-laboratório) registra todas e segue. Bisect no fork não ajuda |
| `disagrees about version of symbol`, `version magic` | Módulo de outra compilação | `check_modules.py --installed`. Não desligue a checagem: aceitar esse módulo corrompe memória |
| `arm-smmu` com `Unhandled context fault` | Um dispositivo usa memória sem mapa | Anote o SID e compare com `iommus` no DTB |
| `ufshcd-qcom` com erro ou reset | UFS | **Pare de reiniciar.** Colete e volte à ROM de antes |
| `probe deferral` no fim do log | Falta um fornecedor de relógio, regulador ou GPIO | Arquivo `deferred` da coleta |
| Log cortado, sem panic | Watchdog, TrustZone ou queda de tensão | Veja se `qcom-wdt` carregou |

O patch 0006 da árvore do aparelho faz o kernel reiniciar depois de um oops em vez de seguir com a memória corrompida. O `qcom-wdt` está no ramdisk e na lista do primeiro estágio, conferido por `check_modules.py`.

## 3. `first_stage_mount` falha

O aparelho vai sozinho para o recovery. **Já excluído no computador**, se a build passou: UFS, PHY e relógios dentro do `Image`, `boot_devices` no começo da cmdline, `fstab` no ramdisk, formatos e tamanhos de `super`.

| Mensagem | Verificação |
|---|---|
| `partition(s) not found after polling timeout: …` | O UFS não apareceu, ou `androidboot.boot_devices` não é o do DTB. Compare com `cmdline` |
| `Failed to mount /system` | A linha anterior diz se é o device mapper, o formato ou o `super` |
| `Failed to mount …` em `vendor_dlkm` ou `odm` | EROFS com EXT4 de reserva. Rode `check_super.py` nas imagens |
| `Failed to mount an un-encryptable, interrupted, or wiped partition` | `/data` veio de outra ROM. Formate no recovery |

## 4. Init ou serviços em loop

| Procure | Verificação |
|---|---|
| `critical process '…' exited 4 times` | O nome do serviço. O defeito está no `logcat` ou no tombstone dele |
| `binder` ausente em `/dev/binderfs` | O Binder deste kernel é só em Rust. `CONFIG_ANDROID_BINDER_IPC_RUST` tem que estar na `.config`. Ligar o LTO do kernel o remove sem aviso |
| `avc: denied` | `check_sepolicy.py` compila a política inteira. Corrija o rótulo ou a permissão mínima. **Nunca passe para permissive** |
| `CANNOT LINK EXECUTABLE` | Biblioteca ou namespace. `readelf -d` no arquivo instalado |
| Um HAL que o cliente espera e não existe | Compare `servicos` com [hal-matrix.md](hal-matrix.md) |
| `netbpfload` ou `bpfloader` com erro | Só aqui vale investigar o caminho de BPF. Veja os rótulos em `selinux`. O v7.4 os gera certos na VM, então não aplique a correção do kernel 7.3 de novo |

## 5. O ADB responde e a tela fica preta

Siga a imagem do painel para cima:

1. **Painel.** `dmesg` diz `detected S6E3FC3/AMS646YD01`, `EA8079B/AMS646YB01` ou `EA8076A/AMS646UJ10`, com o `lcd_id`. `reading ID register` com `failed` é o DSI ou a alimentação. `unknown lcd_id` é um painel novo.
2. **Placa de vídeo.** `ls -l /dev/dri`. A do `msm` pode ser `card0` ou `card1`. O port a encontra pelo conector DSI, não pelo número.
3. **Compositor.** `dumpsys SurfaceFlinger --display-id` tem que listar uma tela na porta 0. Se não listar, o compositor pode ter iniciado antes de o `msm` se registrar. Reinicie o serviço dele e veja se a imagem aparece.
4. **GPU.** `dumpsys SurfaceFlinger | grep GLES` tem que citar o FD650. `llvmpipe` ou SwiftShader significa que a GPU não entrou. Serve para diagnóstico, não para uso.
5. **Brilho.** `cat /sys/class/backlight/*/brightness`. Zero com o resto certo é só luz de fundo.

Se a tela só falha a 120 Hz, fixe 60 Hz e compare os dois `dmesg` antes de mexer no painel.

## 6. A animação não termina, ou o bloqueio volta

Procure a primeira exceção, não a última: `FATAL EXCEPTION IN SYSTEM PROCESS`, `WATCHDOG KILLING SYSTEM PROCESS` ou um `FATAL EXCEPTION` do SystemUI. O registro `logcat-anterior` da coleta traz o que veio antes do reinício.

- Se foi o SystemUI, desligue as mudanças do r8q em `frameworks/base` com `patches.py revert` e compile de novo. É uma série só, o grupo `udfps`.
- O bloqueio que volta depois de destravar já está corrigido no crDroid 17.0. O patch do mantenedor é a mesma correção.
- **Não remova a tela de bloqueio para contornar.** Sem ela, o resto do teste não vale.

## 7. A interface abre, mas perde rede ou demora a acordar

| Parte | Procure | Observação |
|---|---|---|
| Modem | `mhi`, `sahara`, `Synced EFS region`, `Lost EFS region` | O SDX55 é um chip separado, ligado por PCIe. O serviço que o alimenta é o `sdx55_sahara` |
| QRTR | `qrtr-cfg` antes do ModemManager | A ordem está no `init.r8q.rc` |
| SIM | `persist.radio.multisim.config` | Vem do EFS, `ssss` ou `dsds` |
| Wi-Fi | `ath11k_pci` | O autor do kernel provocou três falhas e relata recuperação. Nenhum teste nosso |
| Suspensão | Arquivo `suspensao`: sucessos, falhas e o último dispositivo que recusou | |

Compare quatro noites curtas de 30 minutos: sem nada, só com Wi-Fi, só com dados, com os dois. A que não dorme aponta o culpado. Com o kernel no caminho normal, o modem vai para M3 e o PCIe desliga. Se isso falhar uma vez, ele passa a manter o enlace ligado até reiniciar, e a bateria cai mais rápido.

**Nunca leia `/sys/kernel/debug/mhi_satellite` recursivamente.** Ler `hello` ou `probe` manda um comando ao processador do outro lado, e o próprio código chama o segundo de destrutivo.

## Parece defeito, mas não é

| O que você vê | Por quê |
|---|---|
| Carga lenta abaixo de 15 °C ou acima de 42 °C | O patch 0004 do kernel limita a corrente. Ver [kernel-7.4.md](kernel-7.4.md#o-que-muda-na-carga-da-bateria) |
| Alto-falante mudo, com fone e Bluetooth normais | O port não toca sem o firmware que protege o alto-falante. Ver [hal-matrix.md](hal-matrix.md#áudio) |
| `KASLR disabled due to lack of seed` | O bootloader entrega a semente zerada |
| `clearing mode-recovery, left by the last restart` | O bootloader não apagou o pedido de recovery, e o kernel apagou. Anote, porque isso responde uma dúvida deste port |
| `No NXP NCI controller` ou `No S3FWRN5 controller` | O kernel procura os dois e só um existe |
| `No controller answering … not fitted` no toque | O mesmo, para o Zinitix |
| `adb root` recusado em `userdebug` | O crDroid pede a opção "Depuração com root" nas opções do desenvolvedor |
| `ro.build.type=user` em uma build `userdebug` | O crDroid disfarça. Identifique a build por `ro.build.version.incremental` |

## A variante de laboratório

Abre um console root, inicia o `adbd` antes de `/data` e liga os detectores de travamento. Compila em uma pasta separada:

```bash
R8Q_VARIANT=lab tools/build_rom.sh ~/r8q
```

O ADB dela não pede autorização, e `adb root` funciona no Android e no recovery. Nas builds normais não funciona em nenhum dos dois: o crDroid põe `ro.debuggable=0` também na `userdebug`, e o recovery nega até `/sys/fs/pstore`. Sem ela, leia o log na tela do recovery, em **Advanced → View recovery logs**.

Com ela, qualquer computador ligado ao cabo tem root. Use só para o diagnóstico, sem dados pessoais e sem SIM, e troque pela build diária em seguida. As builds normais ignoram esse arquivo.

## Registre cada falha

Uma falha sem hipótese contrária vira palpite. Copie este modelo para a issue ou o PR:

```
Aparelho:            r8q-a, SM-G781B, placa 8, painel AMS646YD01
Build:               r8q.<sha12>, variante, grupos
Última etapa provada: (uma das sete acima) e a linha de log que a prova
Hipótese:
Evidência contrária:  o que não combina com a hipótese
Mudança mínima:       um patch, uma opção ou um módulo
Teste que a refuta:   o resultado que me faria abandonar a hipótese
Resultado:
```

Diminuir o nível de um log não corrige nada.

### Bisect

Só faça bisect entre duas versões que você consegue repetir.

- **Kernel.** O fork é uma linha reta de 385 commits, do `v7.4` a `a7ffdddc4caa`. Os doze últimos são de 31 de dezembro: a branch `r8q-7.4-bringup` para antes deles, em `cb117b4283a5`. O suporte ao bootloader da Samsung é o commit 372. Em qualquer ponto antes dele, aplique `840c063c9378` por cima, senão o aparelho não inicia e o bisect acusa o commit errado. Pode haver conflito no DTS. Antes do commit 381, o alto-falante sai baixo: o kernel ainda não recebe a calibração dele.
- **Módulos.** Kernel e módulos são trocados juntos. Um `boot.img` novo com o `vendor_dlkm` antigo não carrega os módulos.
- **Correções deste repositório.** `tools/patches.py revert --project` desfaz a série de um projeto.
- **ROM.** Compile dois manifestos de `manifests/lock`. O [check_remotes.py](../tools/check_remotes.py) mostra o que andou desde a trava.

## O mínimo para pedir ajuda

Mande `resumo.json`, `pstore.txt`, `dmesg.txt` e a linha da tabela que combina com o seu caso. Só isso já separa as sete etapas. **Não mande** a pasta de `backup.py`, dumps, nem prints com número de telefone ou IMEI.
