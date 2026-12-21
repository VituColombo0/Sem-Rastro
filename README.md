# Sem-Rastro

> Processa imagens e mede, em ensaios controlados, quanto da aparência original e das marcas de teste permanece depois da transformação.

![Status](https://img.shields.io/badge/status-prot%C3%B3tipo-orange) ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

> [!NOTE]
> Protótipo do hackathon entre universidades. A versão 0.3.10 ajusta a luminosidade em cenas texturizadas e oferece uma etapa adicional de correção local de cor. Os leitores de marcas só avaliam a saída depois de gerar o PNG. O resultado de uma prova vale para os leitores, chaves e imagens avaliados.

> [!CAUTION]
> Use apenas imagens que você tem autorização para modificar. Guarde os originais e as informações de proveniência. Um resultado negativo não certifica autoria, anonimato ou ausência de outras marcas.

**Sumário** · [Sobre](#sobre) · [Funcionalidades](#funcionalidades) · [Arquitetura](#arquitetura) · [Requisitos](#requisitos) · [Instalação](#instalação) · [Uso](#uso) · [Configuração](#configuração) · [Testes](#testes) · [Estrutura](#estrutura-do-projeto) · [Solução de problemas](#solução-de-problemas) · [Equipe](#equipe) · [Licença](#licença)

## Sobre

Metadados do arquivo e sinais embutidos nos pixels exigem verificações diferentes. O Sem-Rastro gera um PNG e um relatório para cada imagem, pela linha de comando ou por uma API local. O modo completo regenera a imagem antes de consultar os leitores de marcas. As verificações de qualidade orientam a composição da saída.

## Funcionalidades

- Corrige a orientação EXIF e converte perfis de cor compatíveis para sRGB.
- Processa lotes com subpastas sem substituir arquivos existentes.
- Aplica ruído leve por padrão e oferece limpeza exclusiva de metadados.
- Mede SSIM, PSNR e, no modo completo, LPIPS com AlexNet.
- Confere a estrutura do PNG, os metadados e a presença de manifesto C2PA.
- Executa provas pareadas com mensagens DWT novas, RivaGAN, Stable Signature e TrustMark Q.

## Arquitetura

```mermaid
flowchart LR
    A[CLI ou API] --> B[Validar e orientar]
    B --> C[Transformar pixels]
    C --> D[Remover metadados]
    D --> E[Codificar e validar PNG]
    E --> F[Medir qualidade e sinais]
    F --> G[PNG e relatório]
```

No modo completo com SD-Turbo, o plugin combina uma regeneração por difusão e uma reconstrução determinística pelo autoencoder do modelo. Ajusta cor e luminosidade separadamente. Seleciona a primeira proposta com mudança de pixels, SSIM acima de 0,85 e LPIPS abaixo de 0,10. Pode reduzir a intensidade da correção uma vez e só aceita a mudança se o SSIM subir e o LPIPS cair. Os leitores recebem o PNG já definido. O avaliador de prova roda fora dos plugins e guarda as chaves de teste. A [descrição do protocolo](docs/avaliacao.md) detalha as métricas e o critério de aprovação.

## Requisitos

- Python 3.10 ou superior e [uv](https://docs.astral.sh/uv/). A validação completa usou Linux, Python 3.12 e uma RTX 5070.
- Para a difusão, prefira GPU com CUDA. O primeiro uso baixa pesos de modelos. A geração de amostras com `--gerar` exige CUDA.
- Para reproduzir a prova, prepare os pesos do leitor em um ambiente separado. Consulte [como reproduzir](docs/avaliacao.md#reprodução).

## Instalação

1. Abra a raiz de uma cópia desta versão do projeto. Instale o núcleo com as versões do arquivo `uv.lock`.

   ```bash
   uv sync --locked --inexact
   ```

2. Para habilitar o modo completo, a API, os testes e as baterias, instale os extras.

   ```bash
   uv sync --locked --all-extras --inexact
   ```

O núcleo dispensa Torch, OpenCV e FastAPI. Os extras também podem ser instalados separadamente. Use `api` para o serviço, `difusao` para regeneração direta, `completo` para a medição perceptual, `bateria` para a prova e `dev` para os testes leves. Evite instalar duas distribuições do OpenCV no mesmo ambiente.

## Uso

Substitua o arquivo de exemplo por uma imagem ou pasta local. A entrada e a saída devem ser separadas. Sem `--novo-lote`, o destino precisa ser novo ou vazio. Com essa opção, cada chamada cria uma subpasta exclusiva no destino.

```bash
.venv/bin/semrastro dados/geradas/gerada_00.png dados/saida --novo-lote
```

Para remover somente metadados e manter os pixels da referência orientada, use a etapa explícita. Essa é a opção compatível com cinza de 16 bits sem perfil ou transparência.

```bash
.venv/bin/semrastro dados/geradas/gerada_00.png dados/saida --etapas metadados --novo-lote
```

Para regenerar e medir a distância perceptual, use o modo completo.

```bash
.venv/bin/semrastro dados/geradas/gerada_00.png dados/saida --completo --novo-lote --modelo stabilityai/sd-turbo
```

Exemplo de resultado abreviado da versão 0.3.10.

```text
gerada_00.png -> gerada_00.png | SSIM 0.9648 | LPIPS 0.0190 | processado_sem_confirmacao
```

O arquivo `relatorio.json` registra cada item. Confira também `resumo.json`. O estado `processado_sem_confirmacao` indica que os leitores disponíveis não sinalizaram a saída. A imagem pode conter marcas fora do alcance desses leitores.

Para subir a API local em uma porta livre, rode o comando e consulte a porta indicada no terminal.

```bash
.venv/bin/uvicorn semrastro.api:app --host 127.0.0.1 --port 0 --workers 1
```

Consulte `GET /plugins` antes de enviar `POST /limpar`. Os campos multipart são `arquivo`, `etapas` e `modelo`. Só o arquivo é obrigatório. O modo completo corresponde a `etapas=cego`. Veja os [limites, estados e formatos](docs/operacao.md).

## Configuração

| Opção | Padrão | Descrição |
|---|---|---|
| `--etapas` | `ruido_camera,metadados` | Nomes separados por vírgulas. A limpeza de metadados ocorre no fim. |
| `--completo` | Desligado | Executa a transformação cega e a avaliação final. |
| `--modelo` | `stabilityai/sd-turbo` | Seleciona um modelo cadastrado para a etapa cega ou a regeneração direta. |
| `SEMRASTRO_MODELOS` | Objeto JSON vazio | Mapeia identificadores permitidos para revisões Git completas. |
| `SEMRASTRO_TOKEN` | Ausente | Restringe os envios locais e remotos por credencial quando configurado. |

## Testes

```bash
.venv/bin/python -m pytest -q -W error -p no:cacheprovider
```

A suíte passou nos 217 testes automatizados. Na bateria com os modelos reais, o modo cego resolveu os três casos pendentes de TrustMark Q e RivaGAN nos dois dispositivos. As seis saídas passaram nas 72 releituras de TrustMark Q.

| Conjunto | CPU | GPU |
|---|---:|---:|
| Três pendências de 0.3.9 | 3/3 | 3/3 |
| 18 imagens originais | 18/18 | 18/18 |
| Regressão, incluindo os grupos acima | 72/72 | 1151/1151 |
| Prova inédita de 20 fontes | 77/80 | 79/80 |

A CPU processou uma seleção dos casos de regressão. Na prova inédita, os dois dispositivos processaram as mesmas 80 entradas válidas. **76/80 (95%)** passaram em ambos. O TrustMark Q sinalizou as quatro saídas reprovadas. Nessa prova, a GPU gerou os mesmos arquivos nas versões 0.3.9 e 0.3.10. Consulte as [medições por família e os casos pendentes](docs/avaliacao.md).

## Estrutura do projeto

```text
semrastro/
├── plugins/          # etapas de transformação
├── detectores/       # medições de sinais e estrutura
├── composicao.py     # composição multiescala
├── percepcao.py      # LPIPS e limites de qualidade
├── pipeline.py       # normalização, execução e verificação final
├── cli.py            # linha de comando
└── api.py            # FastAPI
bateria/              # desenvolvimento e prova independente
tests/                # testes de contrato e regressão
docs/                 # operação e protocolo de avaliação
dados/                # entradas, saídas e pesos locais fora do Git
```

## Solução de problemas

| Sintoma | Causa provável | Correção |
|---|---|---|
| Destino ocupado | Já existe um lote | Use `--novo-lote`. |
| HTTP 503 | Dependência ausente ou leitura inconclusiva | Confira `GET /plugins`, os pesos e o relatório. |
| Memória de GPU insuficiente | Modelos concorrentes | Confira a memória disponível e use um processo por GPU. |
| Sinal persistente | O tratamento não eliminou a evidência medida | Preserve o relatório e revise o resultado antes de usá-lo. |

## Equipe

Desenvolvido por Victor Colombo e equipe do LAOB.

## Licença

[MIT](LICENSE). Os modelos e conjuntos de dados externos têm termos próprios.
