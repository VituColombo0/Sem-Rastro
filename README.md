# Sem-Rastro

> Pipeline modular que remove metadados e marcas d'água de imagens geradas por IA e mede o resultado numa bateria de testes.

![Status](https://img.shields.io/badge/status-prot%C3%B3tipo-orange) ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

> [!NOTE]
> Protótipo em desenvolvimento para um hackathon entre universidades.

> [!CAUTION]
> Use apenas em conteúdo que você tem direito de modificar e em contextos autorizados.

## Sobre

Geradores de imagem deixam traços de três tipos: metadados (EXIF, XMP, C2PA, parâmetros em PNG), marcas d'água invisíveis nos pixels e padrões estatísticos do modelo. O Sem-Rastro trata cada tipo com um plugin independente, roda os plugins em sequência e gera um relatório com o que foi removido e quanto da qualidade se manteve. Métodos novos entram como plugins, sem mexer no núcleo.

## Funcionalidades

- Remove metadados regravando apenas os pixels.
- Aplica ruído de sensor, microrredimensionamento e recompressão JPEG.
- Regenera a imagem por difusão em força baixa (extra `difusao`, precisa de GPU).
- Mede a qualidade (SSIM e PSNR) e verifica se sobraram metadados.
- Processa pela linha de comando ou pela API web.

## Arquitetura

```mermaid
flowchart LR
    A[Arquivo] --> B[Pipeline]
    B --> P1[metadados] --> P2[ruido_camera] --> P3[regeneracao]
    P3 --> D[Detectores e qualidade]
    D --> R[Imagem limpa + relatório JSON]
```

Cada plugin fica em `semrastro/plugins/` e se registra com `@registrar`. A ordem das etapas é escolhida por chamada.

## Requisitos

- Python 3.10 ou mais novo
- [uv](https://docs.astral.sh/uv/) (recomendado)
- Para `regeneracao`: GPU NVIDIA com CUDA e cerca de 5 GB livres para o modelo

## Instalação

1. Clone o repositório:

```bash
git clone https://github.com/VituColombo0/Sem-Rastro.git
```

2. Crie o ambiente e instale:

```bash
cd Sem-Rastro && uv venv && uv pip install -e ".[dev]"
```

3. Para a regeneração por difusão, instale o extra:

```bash
uv pip install -e ".[difusao]"
```

## Uso

Limpe uma pasta de imagens (saída e `relatorio.json` vão para `dados/saida`):

```bash
.venv/bin/semrastro dados/entrada dados/saida
```

Escolha as etapas:

```bash
.venv/bin/semrastro dados/entrada dados/saida --etapas metadados,ruido_camera,regeneracao
```

Suba a API web (`GET /plugins`, `POST /limpar`):

```bash
.venv/bin/uvicorn semrastro.api:app --port 8000
```

## Testes

```bash
.venv/bin/pytest -q
```

Passou quando todos os testes aparecem como `passed`.

## Estrutura do projeto

```text
semrastro/
├── plugins/       # uma técnica de remoção por arquivo
├── detectores/    # verificação de metadados e qualidade
├── pipeline.py    # roda as etapas e monta o relatório
├── cli.py         # linha de comando
└── api.py         # API web (FastAPI)
tests/             # bateria de testes
dados/             # entrada e saída locais (fora do git)
```

## Roadmap

- Detectores de marca d'água abertos na bateria de testes
- Painel web com antes e depois e administração de plugins
- Suporte a vídeo, áudio e texto

## Equipe

Desenvolvido por Victor Colombo e equipe.

## Licença

[MIT](LICENSE)
