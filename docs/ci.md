# CI e máquina de build

**Situação em 2027-01-01**: os comandos dos quatro workflows rodaram nesta máquina, e o `actionlint` os aceita. O que rodou no GitHub está na descrição do PR.

## O que roda e onde

| Workflow | Quando | Máquina | O que confere | O que não confere |
| --- | --- | --- | --- | --- |
| `check` | Todo PR e todo push na `main` | Do GitHub | Manifesto, séries, ferramentas e fixtures boas e ruins, sem rede. O produto resolvido, e a digital, o modem, o Wi-Fi e o piso da GPU no host | Que a ROM compila |
| `kernel` | PR que mexe na série, e a pedido | Do GitHub | No PR, se cada grupo, cada perfil e tudo junto aplicam. A pedido, compila, compara com a referência e roda a VM | Que o telefone inicia. O Clang é o do LLVM, não o da ROM |
| `remotes` | Segunda-feira e a pedido | Do GitHub | Se os commits fixados ainda existem | Pode falhar por limite de acesso, sem defeito daqui |
| `build` | Só a pedido, em branch protegida | Sua, com o rótulo `r8q-build` | Tudo: sincroniza, compila e confere as imagens | Que a ROM inicia no telefone |

Uma máquina do GitHub não tem disco para compilar o Android. Por isso o PR verde diz que a estrutura está certa, e só isso.

Compilar o kernel e rodar a VM leva perto de uma hora por conjunto na máquina do GitHub, então fica a pedido. Em repositório privado, esses minutos saem da cota da conta: `cada-grupo-sozinho` são 20 conjuntos. Na sua máquina é mais rápido e de graça, com [build_kernel.sh](COMPILAR-NA-MINHA-MAQUINA.md#4-kernel-rápido).

## O mesmo no seu computador

```bash
python3 tests/run.py
```

```bash
python3 tests/product/run.py ~/r8q-produto --group udfps --group shader-cache --group cpu-shares
```

O primeiro leva perto de um minuto e não usa rede. O segundo baixa makefiles em commits fixos.

## Máquina de build

| Item | Valor |
| --- | --- |
| Sistema | Linux x86-64, de preferência uma VM só para isto |
| RAM | 64 GB |
| Disco | 400 GB livres para começar. Conte mais 150 GB por variante extra e o tamanho do ccache |
| Programas | `repo git git-lfs python3 curl zip unzip m4 make cc flex bison` |
| Rótulo do runner | `r8q-build` |

`tools/build_rom.sh` confere isto antes de baixar qualquer coisa. O valor de 150 GB é estimativa, não medida.

No arquivo `.env` do runner:

```ini
R8Q_WORKSPACE=/srv/r8q/android
R8Q_CCACHE=/srv/r8q/ccache
```

Use um usuário sem `sudo`, sem chave SSH, sem login do GitHub e sem chaves de assinatura. A máquina não precisa de nenhum segredo, e o workflow não pede nenhum.

### O ponto fraco

O diretório do Android tem centenas de GB, então a máquina guarda estado entre builds. Quem rodar código nela uma vez pode envenenar a próxima build.

Em um PR, vale o arquivo de workflow **do PR**. Um fork pode trocar `runs-on` para `r8q-build` e tentar rodar o que quiser. O `if` de `build.yml` não impede isso, porque o ataque usa outro arquivo. Quem impede são as configurações do repositório:

1. Em **Settings → Actions → General**, exija aprovação para todo colaborador externo. Antes de aprovar, leia o que o PR muda em `.github/`.
2. Em **Settings → Environments**, crie `r8q-build` com revisor obrigatório e só branches protegidas.
3. Proteja a `main`: PR revisado, `check` verde e sem force-push.
4. Em uma organização, ponha a máquina em um grupo de runners restrito a este repositório e ao `build.yml`.
5. **Deixe o runner desligado e ligue só para compilar.** É a proteção mais simples e a única que não depende das outras quatro.

Com o repositório público e um só mantenedor, compilar à mão com `tools/build_rom.sh` é mais seguro que manter um runner.

## O que sai da máquina

O workflow envia só `publico/`, por 14 dias. Leia antes de compartilhar.

| Pasta | Conteúdo |
| --- | --- |
| `publico/` | Manifesto exato, `.config`, série e hashes dos patches, SHA-256 das imagens, relatório das conferências, versões do compilador, avisos de licença e erro da build já sem dados pessoais |
| `privado/` | `vmlinux`, `System.map` e onde estão os símbolos |
| `out/` e `out-<variante>-<perfil>-<id>/` | ZIP da ROM e imagens |

O ZIP não sai porque leva firmware da Samsung sem licença conhecida. Os símbolos ficam porque só servem com a build exata, e você vai precisar deles para ler um tombstone.

## Antes de distribuir uma ROM

Hoje **não dá**. Falta resolver, nesta ordem:

1. A licença dos arquivos listados em [FIRMWARE.md](../research/FIRMWARE.md), ou uma build que não os inclua.
2. Chaves próprias de assinatura. Sem `vendor/lineage-priv/keys`, a ROM sai com a chave pública de teste, e qualquer pessoa assina uma atualização que o recovery aceita.
3. O código do kernel de cada build, como pede a GPL: a origem em `versoes.txt`, a pasta `patches/kernel` no mesmo commit, `kernel.config` e estes scripts.
4. Os avisos de `licencas/` junto do download.
5. Um aparelho em que ela tenha iniciado.

## Manutenção

- As actions e os dois programas baixados estão fixados por SHA. Ao trocar, leia a mudança e atualize o comentário da versão.
- Um grupo novo em `patches/series.json` precisa aparecer em `build.yml`. Se muda o kernel, marque `kernel: true`, e ele entra na lista de grupos e na matriz do `kernel`. Um teste cobra isso.
- Ao mudar a base de um projeto, gere o manifesto congelado de novo com `tools/freeze_manifest.py`.
