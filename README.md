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

Testes de unidade:

```bash
.venv/bin/pytest -q
```

Passou quando todos os testes aparecem como `passed`.

Bateria de remoção (insere uma marca d'água invisível DWT-DCT-SVD em cada imagem, roda as combinações de etapas e mede):

```bash
.venv/bin/python bateria/rodar.py --gerar 10
```

Resultado com 10 imagens geradas por sd-turbo numa RTX 5070:

| Etapas | Marca removida | SSIM | Segundos/imagem |
|---|---|---|---|
| metadados | 0% | 1,00 | 0,04 |
| metadados + ruido_camera | 0% | 0,94 | 0,06 |
| metadados + regeneracao | 100% | 0,72 | 0,6 (inclui carregar o modelo) |

Para usar suas imagens, passe a pasta: `.venv/bin/python bateria/rodar.py dados/entrada`.

Bateria com arquivos reais (C2PA e classificador aberto de imagem de IA):

```bash
.venv/bin/python bateria/arquivos_reais.py --c2pa dados/web/c2pa --ia dados/web/hf/0 --reais dados/web/hf/1
```

Fontes usadas: 10 JPEGs com Content Credentials dos [C2PA public test files](https://c2pa.org/public-testfiles) e 40 imagens de IA + 40 fotos reais do dataset [julienlucas/midjourney-dalle-sd-nanobananapro-dataset](https://huggingface.co/datasets/julienlucas/midjourney-dalle-sd-nanobananapro-dataset) (MIT).

| Teste | Antes | Depois |
|---|---|---|
| Manifesto C2PA presente | 10 de 10 | 0 de 10 |
| Imagens de IA classificadas como IA (`umm-maybe/AI-image-detector`) | 13 de 40 | 13 de 40 |

O classificador reconhece só um terço das imagens de IA originais, então ele ainda não serve para medir a assinatura estatística; trocar por um detector mais forte está no roadmap.

## Estrutura do projeto

```text
semrastro/
├── plugins/       # uma técnica de remoção por arquivo
├── detectores/    # verificação de metadados e qualidade
├── pipeline.py    # roda as etapas e monta o relatório
├── cli.py         # linha de comando
└── api.py         # API web (FastAPI)
tests/             # testes de unidade
bateria/           # bateria de remoção com métricas
dados/             # entrada e saída locais (fora do git)
```

## Solução de problemas

| Sintoma | Causa | Correção |
|---|---|---|
| `torch.OutOfMemoryError` na regeneração | Outro processo ocupa a GPU | Veja com `nvidia-smi` e espere liberar; o modelo precisa de ~3 GB |
| Regeneração muito lenta | Rodando em CPU | Use uma máquina com GPU NVIDIA; metadados e ruído funcionam bem em CPU |
| `metadados` não tira a marca d'água | Marca está nos pixels, não no arquivo | Inclua a etapa `regeneracao` |

## Roadmap

- Detector de imagem de IA mais forte para medir a assinatura estatística
- Melhorar a qualidade da regeneração (SSIM acima de 0,85)
- Painel web com antes e depois e administração de plugins
- Suporte a vídeo, áudio e texto

## Equipe

Desenvolvido por Victor Colombo e equipe.

## Licença

[MIT](LICENSE)
