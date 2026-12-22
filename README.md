# Sem-Rastro

> Processa imagens e mede, em ensaios controlados, quanto da aparência original e das marcas de teste permanece depois da transformação.

![Status](https://img.shields.io/badge/status-prot%C3%B3tipo-orange) ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

> [!NOTE]
> Protótipo do hackathon entre universidades. A versão 0.4.0 acrescenta uma dessincronização geométrica imperceptível antes do modo cego e foi testada com seis famílias de marcas, duas delas nunca usadas na calibração. Os leitores de marcas avaliam o PNG depois de definir seus pixels. Os resultados valem para as amostras, os leitores e as mensagens avaliados.

> [!CAUTION]
> Use apenas imagens que você tem autorização para modificar. Guarde os originais e as informações de proveniência. Um resultado negativo não certifica autoria, anonimato ou ausência de outras marcas.

**Sumário** · [Sobre](#sobre) · [Funcionalidades](#funcionalidades) · [Arquitetura](#arquitetura) · [Requisitos](#requisitos) · [Instalação](#instalação) · [Uso](#uso) · [Configuração](#configuração) · [Testes](#testes) · [Estrutura](#estrutura-do-projeto) · [Solução de problemas](#solução-de-problemas) · [Equipe](#equipe) · [Licença](#licença)

## Sobre

Metadados do arquivo e sinais embutidos nos pixels exigem verificações diferentes. O Sem-Rastro gera um PNG e um relatório para cada imagem, pela linha de comando ou por uma API local. O modo completo regenera a imagem antes de consultar os leitores de marcas. As verificações de qualidade orientam a composição da saída.

## Funcionalidades

- Corrige a orientação EXIF e converte perfis de cor compatíveis para sRGB.
- Processa lotes com subpastas sem substituir arquivos existentes.
- No modo completo, aplica uma microrrotação (0,5° a 0,8°) com zoom de 2 a 3% antes da regeneração. Isso desalinha marcas lidas por correlação.
- Aplica ruído leve por padrão e oferece limpeza exclusiva de metadados.
- Mede SSIM, PSNR e, no modo completo, LPIPS com AlexNet.
- Confere a estrutura do PNG, os metadados e a presença de manifesto C2PA.
- Executa provas pareadas com mensagens DWT novas, RivaGAN, Stable Signature, TrustMark Q e duas famílias fora da calibração (DWT-DCT e espalhamento espectral).

### Resultado da versão 0.4.0

São 20 fontes novas (10 imagens de IA e 10 fotos), e cada uma recebeu cada marca separadamente. A tabela completa está em [docs/avaliacao.md](docs/avaliacao.md#versão-040-dessincronização-geométrica).

| Marca | Válidas | Marca removida | Aprovadas no critério completo | Reprovadas só por alarme falso do leitor |
|---|---:|---:|---:|---:|
| DWT nova | 20 | 20 | 19 | 1 |
| RivaGAN | 20 | 20 | 19 | 1 |
| Stable Signature | 20 | 20 | 20 | 0 |
| TrustMark Q | 20 | 20 | 20 | 0 |
| DWT-DCT (fora da calibração) | 6 | 6 | 6 | 0 |
| Espalhamento espectral (fora da calibração) | 20 | 20 | 18 | 2 |

Sem a etapa geométrica, a versão 0.3.12 removeu a marca espectral em **0 de 20** casos.

> [!WARNING]
> **Detectores de estilo de IA não são enganados.** Com as mesmas 20 fontes, o detector aberto `haywoodsloan/ai-image-detector-deploy` marcou como IA 8 de 10 imagens de IA antes e 10 de 10 depois. Nas fotos reais, foi de 0 de 10 para 4 de 10. `Organika/sdxl-detector` foi de 8 para 7 de 10. Ruído de câmera e recompressão JPEG depois da limpeza não mudaram esse quadro. O Sem-Rastro remove proveniência explícita (metadados, C2PA) e marcas d'água, mas não a aparência estatística de imagem gerada.

## Arquitetura

```mermaid
flowchart LR
    A[CLI ou API] --> B[Validar e orientar]
    B --> G0[Dessincronizar geometria]
    G0 --> C[Transformar pixels]
    C --> D[Remover metadados]
    D --> E[Codificar e validar PNG]
    E --> F[Medir qualidade e sinais]
    F --> G[PNG e relatório]
```

No modo completo, a primeira etapa gira e amplia a imagem de leve, com valores sorteados a partir do conteúdo e não gravados no relatório. SSIM e LPIPS passam a comparar a saída com a referência já alinhada a essa geometria. Com SD-Turbo, o plugin cego combina uma regeneração por difusão e uma reconstrução determinística pelo autoencoder do modelo. Ajusta cor e luminosidade separadamente. Seleciona a primeira proposta com mudança de pixels, SSIM acima de 0,85 e LPIPS abaixo de 0,10. Pode atenuar a composição e depois ajustar a diferença entre a proposta e a entrada, sem repetir a difusão. Cada ajuste precisa elevar o SSIM e reduzir o LPIPS. Os leitores recebem o PNG já definido. O avaliador de prova roda fora dos plugins e guarda as chaves de teste. A [descrição do protocolo](docs/avaliacao.md) detalha as métricas e o critério de aprovação.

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

Substitua o arquivo de exemplo por uma imagem ou pasta local. A entrada e a saída devem ser separadas. Sem `--novo-lote`, o destino precisa ser novo ou vazio. Com essa opção, cada chamada cria uma subpasta exclusiva no destino. Use diretórios reais, sem links simbólicos.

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

Exemplo abreviado da 0.3.12 na GPU (na 0.4.0 a lista de etapas começa por `dessincronizar`).

```text
gerada_00.png -> gerada_00.png | SSIM 0.9649 | LPIPS 0.0189 | processado_sem_confirmacao
```

O arquivo `relatorio.json` registra cada item. Confira também `resumo.json`. O estado `processado_sem_confirmacao` indica que os leitores disponíveis não sinalizaram a saída. A imagem pode conter marcas fora do alcance desses leitores.

Para subir a API local em uma porta livre, rode o comando e consulte a porta indicada no terminal.

```bash
.venv/bin/uvicorn semrastro.api:app --host 127.0.0.1 --port 0 --workers 1
```

Consulte `GET /plugins` antes de enviar `POST /limpar`. Os campos multipart são `arquivo`, `etapas` e `modelo`. Só o arquivo é obrigatório. O modo completo corresponde a `etapas=cego`. Veja os [limites, estados e formatos](docs/operacao.md).

### Página de demonstração

Suba a API e abra `http://127.0.0.1:8000/` no navegador. A página envia a imagem, mostra o original e a versão limpa lado a lado, resume metadados, C2PA, SSIM, LPIPS e leitores de marca, e oferece o PNG para baixar.

```bash
.venv/bin/uvicorn semrastro.api:app --host 127.0.0.1 --port 8000
```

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

A suíte completa passou nos 300 testes automatizados. O ambiente leve com o extra `dev` executou 299 e pulou a integração DWT. Instale os extras `dev` e `bateria` para executar todos.

| Conjunto | CPU | GPU | Aprovação nas duas |
|---|---:|---:|---:|
| 26 pendências | 26/26 | 26/26 | 26/26 |
| 18 originais | 18/18 | 18/18 | 18/18 |
| Histórico da 0.3.11 | 1311/1311 | 1311/1311 | 1311/1311 |
| Primeira prova incorporada | 80/80 | 80/80 | 80/80 |
| Desenvolvimento completo | 1391/1391 | 1391/1391 | 1391/1391 |
| Prova independente | 74/78 | 77/78 | 73/78 |

O histórico já inclui os grupos de 26 e 18 entradas. A primeira prova entrou na calibração depois de revelar regressões. A prova independente usou outras 20 fontes, sorteadas com o código congelado. Nela, **93,59%** das entradas válidas passaram nos dois dispositivos. Consulte os [critérios, exclusões e resultados por marca](docs/avaliacao.md).

## Estrutura do projeto

```text
semrastro/
├── plugins/          # etapas de transformação
├── detectores/       # medições de sinais e estrutura
├── composicao.py     # composição multiescala
├── ajuste.py         # correção final de luminância e cor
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
