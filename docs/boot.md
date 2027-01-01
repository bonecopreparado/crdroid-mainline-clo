# Boot e instalação

O bootloader da Samsung inicia o kernel direto, sem U-Boot, GRUB, partições A/B ou `vendor_boot`. Esta página diz o que ele espera encontrar, o que já foi conferido e o que o ZIP de instalação faz no aparelho.

**Situação em 2026-12-31.** Um `boot.img` montado com o kernel e os módulos compilados aqui passa em todas as verificações de [check_boot.py](../tools/check_boot.py). Ele serve só para conferir o formato: o `init` do ramdisk é um texto qualquer, porque a ROM não foi compilada. **Nada iniciou em um aparelho.**

## boot.img

| Item | Valor | Conferido |
|---|---|---|
| Cabeçalho | Android v2, páginas de 4.096 bytes, base 0 | sim |
| Kernel | `Image` sem compressão, 27.828.736 bytes | sim |
| Ramdisk | LZ4 legado | sim |
| DTB | `qcom/sm8250-samsung-r8q.dtb`, 187.132 bytes, dentro do `boot.img` | sim |
| Tamanho total | 29.134.848 bytes, em uma partição de 67.108.864 | sim |
| Cmdline | 376 bytes, limite de 511, `extra_cmdline` vazio | sim |

São dois números diferentes para o DTB:

- **Endereço de carga:** `0x01f00000`, o valor de `--dtb_offset`. É onde o cabeçalho pede que ele fique na memória. Só o aparelho pode mostrar se o bootloader obedece.
- **Posição no arquivo:** depende do tamanho do kernel e do ramdisk. Na imagem de conferência é o byte 28.946.432.

O kernel ocupa mais memória do que o arquivo, porque zera um espaço extra ao iniciar. Ele tem que terminar antes de `0x01f00000`, senão apaga o DTB e o aparelho para sem log. Hoje sobram 4.096.000 bytes. O `check_boot.py` reprova uma imagem que passe do limite.

## DTB e DTBO

O bootloader aplica um overlay da partição `dtbo` antes de iniciar o kernel. Por isso:

- O DTB precisa de `__symbols__` com o símbolo `soc`. O kernel é compilado com `-@`.
- `qcom,msm-id` é `0x164 0x20001`, e `qcom,board-id` é `8 0`.
- O nó `pon` do PMIC diz como pedir o recovery ao bootloader, com `mode-recovery`. Sem ele, um erro fatal do `init` vira reinício sem fim. O `check_boot.py` reprova a imagem.
- `dtbo.img` tem um overlay de verdade, vazio de conteúdo, para a placa `<8 0>`. **Um arquivo zerado não serve.**

O overlay foi recompilado a partir de `misc/dtbo/r8q-empty.dtso` e saiu idêntico ao `prebuilts/dtbo.img` da árvore. O `fdtoverlay` o aplica no DTB sem erro.

O `dtbo` da Samsung não serve para este kernel: os overlays dela usam símbolos que o DTB do port não tem. Ao voltar para uma ROM com o kernel da Samsung, restaure o `dtbo` original.

O `recovery.img` do port leva uma cópia do overlay no cabeçalho, para continuar iniciando depois que o original voltar. Não se sabe se o bootloader lê esse campo.

### Memória reservada

O TrustZone, o hipervisor da Samsung, o modem e a tela de início ocupam faixas fixas da RAM. Se o Linux usar uma delas, o aparelho reinicia sem deixar log. Comparei as faixas do DTS da Samsung com o DTB do port, e todas as que valem em um aparelho de venda estão reservadas. O `check_boot.py` confere essa lista em cada imagem. Um DTB de outra placa SM8250 não passa.

A faixa de 1 MiB em `0x9fa00000` guarda o log de uma queda para o boot seguinte. Ver [diagnosis.md](diagnosis.md).

## Cmdline

O bootloader aproveita só os primeiros 512 caracteres e depois acrescenta os dele, também segundo o mantenedor. `androidboot.boot_devices` e `androidboot.hardware` ficam no começo. Opção de módulo não vai na cmdline, vai em `configs/modprobe/modules.options`.

No aparelho, compare com o que chegou de verdade. O coletor de logs grava isso em `cmdline`.

## Primeiro estágio

UFS, PHY, relógios, IOMMU, device mapper, EROFS, EXT4 e F2FS estão dentro do `Image`. O ramdisk leva 15 módulos, que puxam mais 10, para barramento I2C, carga, tela, toque e watchdog. [check_modules.py](../tools/check_modules.py) segue o UFS no DTB até a raiz e confere que os 19 dispositivos do caminho têm driver antes da montagem.

O recovery compilado pela ROM leva a mesma lista.

### Módulos de outra compilação

A regra do crDroid copia os módulos por cima dos que já estão em `vendor_dlkm` e nunca apaga os antigos. Se um módulo mudar de nome ou virar parte do `Image`, o velho continua na imagem. O `check_modules.py --installed` acusa a sobra na etapa `check`. Para limpar, apague as duas pastas e compile de novo:

```bash
rm -rf "${OUT:?}/vendor_dlkm" "${OUT:?}/obj/PACKAGING/vendor_dlkm_intermediates"
```

## Partições

| Partição | Tamanho declarado na árvore |
|---|---|
| `boot` | 67.108.864 |
| `recovery` | 82.694.144 |
| `dtbo` | 10.485.760 (8.388.608 na árvore do kernel da Samsung) |
| `cache` | 629.145.600 |
| `super` | 10.292.822.016, com um grupo de 10.288.627.712 |

**Esses números vêm do código-fonte, não de um aparelho.** Meça o seu antes de instalar. O [backup.py](../tools/backup.py) mede todas as partições, compara com esta tabela e avisa se alguma for menor.

`vendor`, `odm`, `system_dlkm` e `vendor_dlkm` usam EROFS. `system`, `product` e `system_ext` usam EXT4. [check_super.py](../tools/check_super.py) confere formato, tamanho e soma contra o grupo.

## Montagens

- `efs`, `sec_efs` e `persist` são montadas só para leitura.
- `/data` pode ser F2FS ou EXT4. O `fstab` não pede criptografia. Ver [recovery.md](recovery.md#seus-dados-ficam-sem-criptografia).
- Se `/data` não montar, o Android **não o apaga sozinho**. Ele só formata quando a partição começa zerada. Vindo de outra ROM, o boot para nesse ponto até você formatar os dados no recovery.
- `/recovery` aponta para `/dev/null` de propósito, para a build não trocar o recovery instalado.

## O que o ZIP faz

É sempre uma OTA completa. A incremental é recusada pelo próprio código da árvore. Nesta ordem:

1. Confere se o aparelho é um `r8q`, as ferramentas do recovery, o nome e o tamanho de `super`, `boot`, `dtbo` e `cache`, e que nada está montado.
2. **Formata `cache`** em EXT4.
3. Roda os scripts de `/system/addon.d` da ROM instalada, para guardar o que eles pedem.
4. Refaz a tabela de `super` e grava as sete partições lógicas. Apaga `/data/system/package_cache` e `/data/resource-cache`.
5. Roda os mesmos scripts para devolver o que foi guardado.
6. Grava `dtbo`, lê de volta e confere o hash.
7. Grava `boot`, lê de volta e confere o hash.

Não grava em EFS, persist, modem, bootloader nem recovery. O `recovery.img` vai no ZIP, mas ninguém o instala. Se a gravação parar no meio, o sistema não inicia. O recovery continua lá para repetir a instalação, desde que ele inicie com o `dtbo` novo. [Teste isso antes](recovery.md#7-prove-a-volta-com-a-menor-gravação-possível).

Dois detalhes ficam no `build/tasks/ota.mk` da árvore. Ele informa o tamanho de `cache` às ferramentas de OTA, porque a build só faz isso quando gera uma imagem dessa partição. E troca o patch de recovery por um arquivo vazio, para `vendor` não levar uma segunda cópia do `recovery.img`.

O que descobrimos lendo o instalador e que ele não avisa:

- **Downgrade não é bloqueado.** O crDroid desativou a comparação de datas.
- **Os scripts de `/system/addon.d` rodam como root**, se a ROM instalada for um crDroid 17.0. É assim que o GApps sobrevive à atualização. Um programa com root também pode deixar um script ali. `TARGET_EXCLUDE_BACKUPTOOL := true` desliga.
- **A assinatura pode não valer nada.** Sem chaves próprias, a build usa a chave de teste do AOSP, que é pública. Ver [recovery.md](recovery.md#a-assinatura-da-build).

## Como conferir uma build

Todos estes comandos só leem arquivos:

```bash
tools/check_boot.py --boot "$OUT/boot.img" --recovery "$OUT/recovery.img" --dtbo "$OUT/dtbo.img"
```

```bash
tools/check_super.py --dir "$OUT"
```

```bash
tools/check_ota.py "$OUT"/crDroidAndroid-17.0-*-r8q-v13.2.zip
```

**Nunca rode o instalador no computador para testar.** Ele formata e grava partições.

O [build_rom.sh](../tools/build_rom.sh) roda essas verificações na etapa `check`. Uma aprovação prova a estrutura dos arquivos. Não prova que o aparelho inicia.
