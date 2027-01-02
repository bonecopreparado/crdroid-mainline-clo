# Recuperação

O que fazer antes da primeira gravação, quando parar e como voltar à ROM de antes.

**Situação em 2026-12-31.** O plano foi montado lendo o código do port, o da Samsung e as instruções do LineageOS para este aparelho. **Nenhum passo foi executado em um aparelho.** Se algo aqui não bater com o seu, pare.

## O que você pode perder

| Ação | Consequência |
|---|---|
| Desbloquear o bootloader | **Apaga todos os dados.** Também marca o aparelho para sempre: Samsung Pay, Pasta Segura e outros não voltam nem com o firmware oficial |
| Vir de outra ROM, ou ir para outra | Exige formatar `/data` |
| Perder EFS, `sec_efs` ou a memória do modem | Sem IMEI e sem rede. Só a cópia do mesmo aparelho resolve |
| Perder o celular | Quem o achar lê seus arquivos sem a senha. Veja a próxima seção |

A marca permanente é o comportamento conhecido da Samsung, não algo medido aqui.

## Seus dados ficam sem criptografia

**A tela de bloqueio protege a interface, não os arquivos.** Quem estiver com o aparelho entra no recovery e lê fotos, mensagens e logins sem saber a senha. O `fstab` do port não pede criptografia para `/data`.

**Pedir a senha depois de ligar não prova nada.** O Android mostra as mesmas telas de um aparelho protegido, mas só anota que você entrou e não usa chave nenhuma. O armazenamento do aparelho e o da credencial, que deveriam abrir em momentos diferentes, são duas pastas comuns. Para conferir, `unsupported` quer dizer sem criptografia:

```bash
adb shell getprop ro.crypto.state
```

Ligar a criptografia hoje ajudaria pouco com um PIN curto. As chaves do KeyMint e do Gatekeeper ficam em software, então alguém poderia copiar a partição e testar todos os PINs fora do aparelho. Uma senha longa ainda protegeria. É uma melhoria possível, não está feita e exige formatar `/data`.

Enquanto for assim, não use este port no aparelho que guarda o que você não pode expor.

## A assinatura da build

- **Sem chaves próprias, qualquer pessoa pode assinar uma atualização para o seu aparelho.** O crDroid usa a chave de teste do AOSP, que é pública, quando `vendor/lineage-priv/keys/keys.mk` não existe. A mesma chave dá a um app as permissões do sistema.
- `ro.build.tags` diz `release-keys` em toda build do crDroid, inclusive nessas. Não prova nada. [check_ota.py](../tools/check_ota.py) olha o certificado do ZIP e avisa.
- Não há AVB. O bootloader não confere `boot`, `dtbo` nem `super`. Quem grava uma partição troca o sistema sem que o aparelho avise.
- O ZIP aceita voltar para uma build mais antiga, com falhas já corrigidas.

Guarde as suas chaves fora deste repositório e fora do CI público.

## Antes da primeira gravação

Siga a ordem. Cada passo depende do anterior.

### 1. Identifique o aparelho

| Dado | Como ler antes | Como ler com o port | Por que importa |
|---|---|---|---|
| Modelo | etiqueta ou `ro.boot.em.model` | igual | O 4G e o 5G têm modem e NFC diferentes. Cada um precisa da sua validação |
| Revisão da placa | `ro.boot.revision` | `dmesg`: `androidboot.revision=` | A 9 e a 10 trocam o controlador de NFC |
| Bootloader | `ro.boot.bootloader` | igual | Decide para qual firmware dá para voltar |
| Painel | `backup.py` grava em `identidade.txt` | `dmesg`: `lcd_id 0x` | São três painéis |
| Toque | só com o port | `dmesg`: `fts5cu56a` diz `found`. Um Zinitix ausente diz `not fitted` | São dois controladores |
| NFC | só com o port | `dmesg`: `No NXP NCI controller` ou `No S3FWRN5 controller` aponta o que **não** existe | São dois |
| SIM | quantos cartões a bandeja leva | `persist.radio.multisim.config` | Um ou dois |

- Serve: SM-G780G, SM-G781B, SM-G781N e SM-G7810.
- **Não serve: SM-G780F, o Exynos (`r8s`).** Ele tem outro processador.
- Não foi analisado: SM-G781U, V e W. Não instale.
- **O ZIP só confere `r8q`.** Ele não distingue o modelo 4G do 5G nem olha a versão do firmware.

Ninguém validou nenhum dos modelos ainda. Os resultados vão para a tabela de [status.md](status.md).

### 2. Copie seus dados

O desbloqueio apaga tudo: fotos, conversas e os aplicativos de código de acesso. Abra a cópia em outro aparelho para ter certeza de que ela funciona.

### 3. Guarde o firmware oficial

Baixe o último firmware **do modelo exato**, com o Android 13. O port usa o modem, o som e os sensores que estão nas partições do aparelho, e o LineageOS também exige essa versão.

A letra que limita a volta é a quinta de trás para a frente:

| Bootloader | Revisão |
|---|---|
| `G781BXXS`**`G`**`HYC4` | G |
| `G780GXXS`**`F`**`EYC1` | F |

O aparelho recusa um firmware com a revisão menor que a dele. O arquivo guardado precisa da mesma letra ou de uma posterior. É dele que saem o `boot`, o `recovery` e o `vbmeta` originais, porque o recovery que você vai instalar ocupa o lugar do da Samsung.

### 4. Desbloqueie e instale um recovery

Siga a página do LineageOS para o [modelo 4G](https://wiki.lineageos.org/devices/r8q/variant1/) ou para o [5G](https://wiki.lineageos.org/devices/r8q/variant2/). Ela cobre o desbloqueio, o `vbmeta` e o recovery, e usa a [samloader-rs](https://github.com/topjohnwu/samloader-rs) no Download Mode.

**Siga a ordem dela quando vier da One UI.** Primeiro só o `vbmeta`. O aparelho reinicia e pede para apagar os dados: aceite, e deixe a One UI ligar uma vez. Só depois grave o recovery. No primeiro aparelho, `vbmeta` e recovery foram juntos, e o bootloader passou a abrir só o recovery. Não está provado que foi por isso.

### 5. Faça as cópias privadas

Reinicie no recovery e rode:

```bash
tools/backup.py --out ~/backup-r8q
```

O recovery precisa aceitar `adb root`. **O da build normal deste port não aceita**, só o da [variante de laboratório](diagnosis.md#a-variante-de-laboratório). Por isso, faça a cópia antes de gravar o recovery do port.

Ela copia `efs`, `sec_efs`, `persist`, as três memórias do modem, `boot`, `recovery` e `dtbo`, e confere cada uma com um segundo hash calculado no aparelho. Também mede todas as partições e compara com o que o port espera. **Se ela disser "não instale", não instale.**

Confira a pasta quando for usá-la:

```bash
cd ~/backup-r8q && sha256sum -c SHA256SUMS
```

Guarde uma segunda cópia fora deste computador. **Nunca envie estes arquivos**, nem para quem estiver ajudando. Eles têm o IMEI e as chaves do aparelho.

### 6. Prove que você consegue entrar

Faça duas vezes, com o sistema de antes ainda funcionando.

| Modo | Aparelho desligado | Prova |
|---|---|---|
| Recovery | Ligue o cabo ao computador. Segure volume para cima e ligar | `adb devices` mostra `recovery` |
| Download Mode | Segure os dois botões de volume e ligue o cabo | `samloader detect` encontra o aparelho |

Para sair de uma tela travada, segure volume para baixo e ligar por uns 10 segundos.

No Download Mode, este comando só lê e mostra a tabela física:

```bash
samloader print-pit
```

Anote o nome exato que ela dá a `BOOT`, `DTBO` e `RECOVERY`. São os nomes usados para gravar.

**Não conte com `fastboot boot`.** O bootloader da Samsung fala o protocolo do Download Mode. Não há como experimentar uma imagem sem gravar.

### 7. Prove a volta com a menor gravação possível

O port troca o `dtbo`. O kernel da Samsung precisa do original, e o recovery que você instalou usa o kernel dela. Descubra agora se ele sobrevive à troca, enquanto o sistema de antes está inteiro.

`backup.py` avisa se o recovery não leva o próprio overlay. Mesmo que leve, não se sabe se o bootloader o usa.

Tire o overlay do ZIP e anote o hash:

```bash
unzip -p crDroidAndroid-17.0-*-r8q-v13.2.zip dtbo.img > dtbo-port.img && sha256sum dtbo-port.img
```

No recovery, grave e leia de volta. O hash tem que ser o mesmo:

```bash
adb push dtbo-port.img /tmp/dtbo.img && adb shell 'dd if=/tmp/dtbo.img of=/dev/block/by-name/dtbo bs=4096 && sync && head -c 4096 /dev/block/by-name/dtbo | sha256sum'
```

Reinicie direto no recovery:

```bash
adb reboot recovery
```

- **Voltou com imagem e ADB:** ele não depende do `dtbo`. Devolva o original.
- **Não voltou:** entre no Download Mode e devolva o original por lá. É o mesmo caminho que você usaria no pior caso.

Devolver pelo recovery, conferindo com o hash que está em `SHA256SUMS`:

```bash
adb push ~/backup-r8q/dtbo.img /tmp/dtbo.img && adb shell 'dd if=/tmp/dtbo.img of=/dev/block/by-name/dtbo bs=4096 && sync && sha256sum /dev/block/by-name/dtbo'
```

Devolver pelo Download Mode:

```bash
samloader flash --partition DTBO ~/backup-r8q/dtbo.img
```

Só continue quando o sistema de antes tiver iniciado de novo. Se o recovery não sobrevive, grave também o `recovery.img` do port logo depois de instalar o ZIP.

## Primeiro teste

1. Bateria acima de 60 % e alguém por perto. **O controle de carga só foi testado contra um carregador simulado.** Não deixe carregando sozinho na primeira vez.
2. Confira a build com os comandos de [boot.md](boot.md#como-conferir-uma-build).
3. Instale o ZIP e guarde o log do recovery.
4. Formate `/data` se vinha de outra ROM.
5. Reinicie **no recovery** uma vez. Só depois inicie o Android.
6. O primeiro início pode levar vários minutos na animação.

### Quando parar

| Sinal | O que fazer |
|---|---|
| Três reinícios seguidos antes da animação | Vá ao recovery e colete os logs |
| Cinco minutos sem imagem e sem ADB | Segure volume para baixo e ligar, vá ao recovery e colete |
| Aparelho quente demais para segurar | Desligue e tire do cabo |
| Erro de UFS, EXT4 ou F2FS no log | Não reinicie mais. Colete e volte à ROM de antes |
| Sem rede ou IMEI vazio | **Não grave nada.** Compare os hashes, como na próxima seção |
| O recovery não inicia | Download Mode: grave o `recovery.img` do port, ou o `dtbo` original |

**Depois de uma queda, vá direto ao recovery.** A cada início, o kernel guarda o console da vez anterior e apaga o de antes dela. Se o Android iniciar mais uma vez, a prova some. Os comandos estão em [diagnosis.md](diagnosis.md).

### Depois do primeiro início

Volte ao recovery, copie de novo e compare. EFS, `sec_efs` e `persist` são montadas só para leitura e não podem mudar:

```bash
tools/backup.py --out ~/backup-r8q-depois
```

```bash
diff <(grep -E ' (efs|sec_efs|persist)\.img' ~/backup-r8q/SHA256SUMS) <(grep -E ' (efs|sec_efs|persist)\.img' ~/backup-r8q-depois/SHA256SUMS) && echo iguais
```

As três memórias do modem mudam. Isso é esperado.

## Como voltar

| Para onde | O que gravar | Dados |
|---|---|---|
| Outra build deste port | O ZIP completo dela | Podem não abrir em uma versão mais antiga |
| ROM com o kernel da Samsung | O **`dtbo` original**, depois o ZIP completo da ROM. Ele traz `boot` e sistema. O do LineageOS também traz o `dtbo` | Formatar |
| Firmware oficial | Os arquivos AP, BL, CP e CSC pelo Download Mode, com a revisão igual ou maior | Apagados |

- **`boot` sozinho não volta.** Kernel, `dtbo` e sistema precisam ser da mesma ROM.
- Confira o `dtbo` guardado. Se `backup.py` avisou que ele não é o da Samsung, tire o original do pacote AP do firmware oficial.
- **Não trave o bootloader** enquanto houver qualquer imagem não oficial no aparelho. Ele pode não iniciar mais.

## O que nunca gravar

`efs`, `sec_efs`, `persist`, `mdm1m9kefs1`, `mdm1m9kefs2`, `mdm1m9kefs3`, `mdmddr`, `modem`, `apnhlos` e as partições do bootloader. Também não reparticione. As cópias de EFS e do modem existem para o caso de perda, e só servem no aparelho de onde saíram. Não há comando de restauração aqui de propósito.

Quem escreve em cada partição com o port instalado, segundo a política SELinux compilada:

| Partição | Quem pode |
|---|---|
| `efs`, `sec_efs`, `persist` | Só o `fsck`, antes de montar e se ficaram sujas |
| Memórias do modem | O serviço `sdx55_sahara`, quando o modem pede. Ele recebe tudo antes de gravar. Uma queda de energia no meio ainda pode misturar duas versões, e por isso elas entram na cópia |
| `boot`, `dtbo`, `super` | Ninguém no sistema. Só o recovery |
| `recovery` | Ninguém. O `fstab` aponta para `/dev/null` |
| Bootloader | Ninguém |
