# Sem-Rastro

> Remove metadados, manifestos C2PA e marcas d'água invisíveis de imagens e vídeos gerados por IA, com um app web de arrastar e soltar e um relatório do que foi encontrado e removido.

![Status](https://img.shields.io/badge/status-prot%C3%B3tipo-orange) ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![Testes](https://github.com/VituColombo0/Sem-Rastro/actions/workflows/testes.yml/badge.svg) ![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

![Tela do app: fila de imagens, comparador antes/depois e cartões de C2PA, metadados e qualidade](docs/img/app.png)

> [!NOTE]
> Protótipo desenvolvido para um hackathon entre universidades. Os resultados abaixo valem para as amostras, os leitores e as marcas avaliados. Um resultado negativo não certifica autoria, anonimato ou ausência de outras marcas.

> [!CAUTION]
> Use apenas arquivos que você tem autorização para modificar. Guarde os originais e o relatório de proveniência.

**Sumário** · [Sobre](#sobre) · [Funcionalidades](#funcionalidades) · [Arquitetura](#arquitetura) · [Requisitos](#requisitos) · [Instalação](#instalação) · [Uso](#uso) · [Configuração](#configuração) · [Testes](#testes) · [Estrutura](#estrutura-do-projeto) · [Solução de problemas](#solução-de-problemas) · [Equipe](#equipe) · [Licença](#licença)

## Sobre

Imagens de geradores como ChatGPT e Gemini saem com rastros de origem em três camadas: metadados (EXIF, XMP, IPTC), um manifesto C2PA assinado ("Content Credentials") e, em alguns casos, uma marca d'água invisível nos pixels. O Sem-Rastro lê o que existe no arquivo original, regrava a imagem sem esses rastros e confere o resultado com leitores abertos. Roda no navegador (app local, Docker ou Google Colab), pela linha de comando ou por uma API.

## Funcionalidades

- Envia várias imagens de uma vez pelo navegador (arrastar e soltar), compara antes e depois com uma divisória e baixa tudo num ZIP.
- Identifica quem assinou o C2PA original (por exemplo, `OpenAI OpCo, LLC` ou `Google LLC`), o gerador declarado e o tipo de fonte IPTC (`trainedAlgorithmicMedia`).
- Remove EXIF, XMP, IPTC, textos PNG (como os parâmetros do Stable Diffusion) e o manifesto C2PA, e confere o PNG final bloco a bloco.
- Remove marcas d'água invisíveis no modo completo: microdessincronização geométrica seguida de regeneração por difusão (SD-Turbo) com controle de qualidade (SSIM e LPIPS).
- Remove marcas d'água invisíveis de vídeo com `semrastro-video` (GPU recomendada), mantendo quadros, fps e áudio.
- Limpa metadados e C2PA de vídeo, áudio, PDF e documentos do Office com `semrastro-meta`, incluindo comentários, revisões e imagens embutidas.
- Troca nomes de arquivo que entregam a origem (`ChatGPT Image...png` vira `imagem-0001.png`).
- Corrige a orientação EXIF, converte perfis de cor para sRGB e processa pastas inteiras sem sobrescrever arquivos.

### Resultados

**Imagens reais do ChatGPT e do Gemini** (10 arquivos baixados pelo botão de download dos dois serviços, processados pelo app no modo completo, de 2 a 6 s por imagem numa RTX 5070):

| Rastro | Antes | Depois |
|---|---:|---:|
| Manifesto C2PA (5 da OpenAI, 4 do Google) | 9 de 10 | **0 de 10** |
| EXIF e outros metadados | 4 de 10 | **0 de 10** |
| Marcas d'água TrustMark e DWT lidas na saída | | **0 de 10** |
| Qualidade no modo completo | | SSIM 0,88 a 0,99 · LPIPS 0,004 a 0,089 |

**Marcas d'água invisíveis em imagem** (20 fontes, cada uma com uma marca; "não lida" é ter menos de 85% dos bits certos ou o leitor não acusar a marca):

| Marca | Válidas | Não lida na saída |
|---|---:|---:|
| DWT nova | 20 | 20 |
| RivaGAN | 20 | 20 |
| Stable Signature | 20 | 20 |
| TrustMark Q (Adobe) | 20 | 20 |
| DWT-DCT (fora da calibração) | 6 | 6 |
| Espalhamento espectral | 20 | 20, mas recuperável (ver limites) |

**Foto editada por IA** (12 arquivos de teste, modo completo): nenhum C2PA, metadado ou marca lida na saída, SSIM de 0,851 a 0,930.

**Vídeo** (um clipe de 72 quadros): a leitura do Video Seal caiu de 100% para 55,5% dos bits e a do PixelSeal, de 99,6% para 60,9%. O limiar de detecção é de cerca de 64%, e vídeos sem marca leem de 49% a 62%.

Detalhes, critérios e casos reprovados por alarme falso do leitor: [docs/avaliacao.md](docs/avaliacao.md).

> [!WARNING]
> **Limites conhecidos.** Detectores de "estilo de IA" (medidos com os abertos `haywoodsloan/ai-image-detector-deploy` e `Organika/sdxl-detector`; comerciais como o Hive não foram testados) continuam reconhecendo as imagens como geradas, e a regeneração pode até aumentar essa pontuação. Marcas fechadas, como o SynthID do Google, não têm leitor público, então a remoção delas não pôde ser medida aqui. A marca de espalhamento espectral só sai de posição: um leitor que testa rotações e escalas a recuperou em 6 de 6 imagens; as outras famílias, exceto DWT-DCT (0 de 6), não foram medidas assim. Em vídeo, a remoção foi medida num único clipe com dois detectores, e a margem até o limiar é pequena. Marcas d'água de áudio não são tratadas.

## Arquitetura

```mermaid
flowchart LR
    U[App web, CLI ou API] --> P[Ler proveniência do original]
    P --> V[Validar e orientar]
    V --> G[Dessincronizar geometria]
    G --> R[Regenerar com controle de qualidade]
    R --> M[Remover metadados e C2PA]
    M --> C[Conferir PNG, metadados e marcas]
    C --> S[PNG limpo e relatório]
```

Cada etapa é um plugin em `semrastro/plugins/`. O modo rápido (`metadados`) executa só a limpeza de metadados e C2PA, sem mexer nos pixels. O modo completo (`dessincronizar,cego,metadados`) acrescenta a dessincronização (rotação de 0,5° a 0,8° e zoom de 2 a 3%, sorteados a partir do conteúdo; imagens muito alongadas usam zoom maior) e a regeneração cega, que aceita a primeira proposta com SSIM acima de 0,85 e LPIPS abaixo de 0,10. A leitura de C2PA nunca busca manifesto remoto nem consulta OCSP na rede, para não revelar a terceiros quem está limpando o arquivo. O protocolo de avaliação está em [docs/avaliacao.md](docs/avaliacao.md) e os limites da API em [docs/operacao.md](docs/operacao.md).

## Requisitos

- Linux, macOS ou Windows com Python 3.10 ou superior. Os scripts de inicialização instalam o [uv](https://docs.astral.sh/uv/) sozinhos, sem sudo.
- Modo rápido (metadados e C2PA): qualquer computador.
- Modo completo (marcas d'água): GPU NVIDIA recomendada. Na CPU funciona, mas leva minutos por imagem. O primeiro uso baixa cerca de 5 GB entre PyTorch e o modelo SD-Turbo.
- `semrastro-video` e `semrastro-meta` para vídeo e áudio: `ffmpeg` e `ffprobe` instalados no sistema.
- Sem nada instalado: uma conta Google para usar o notebook do Colab com GPU T4 gratuita.

## Instalação

Escolha uma das formas abaixo. Todas abrem o mesmo app no navegador.

### Sem instalar nada (Google Colab)

[![Abrir no Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/VituColombo0/Sem-Rastro/blob/main/notebooks/Sem_Rastro_Colab.ipynb)

1. Abra o notebook pelo botão acima e troque o ambiente de execução para **GPU T4**.
2. Rode as células em ordem. A célula do app abre a página dentro do Colab e num link para outra aba, e mostra um token aleatório só daquela sessão: copie e cole no campo **Token** da página. Outra célula recebe várias imagens e devolve um ZIP.
3. No fim, rode a célula **Encerrar** e desconecte o ambiente para liberar a GPU.

### Linux e macOS

1. Baixe o projeto e entre na pasta.

   ```bash
   git clone https://github.com/VituColombo0/Sem-Rastro && cd Sem-Rastro
   ```

2. Rode o script. Na primeira vez ele cria o ambiente em `.venv/` a partir do `uv.lock`; nas seguintes só abre o app.

   ```bash
   sh scripts/iniciar.sh
   ```

   Para a versão leve (só metadados e C2PA, sem PyTorch, download bem menor):

   ```bash
   sh scripts/iniciar.sh --leve
   ```

### Windows

1. Baixe o ZIP do repositório (**Code → Download ZIP**) e extraia.
2. Dê dois cliques em `scripts\iniciar.bat`. Com placa NVIDIA, o script instala o PyTorch com CUDA. Para a versão leve, rode no terminal:

   ```bat
   scripts\iniciar.bat --leve
   ```

### Docker

```bash
docker compose up --build
```

O app fica em `http://127.0.0.1:8000`. Esse serviço é a versão leve (só metadados e C2PA); para o modo completo, use o perfil `gpu` abaixo. No contêiner o token é obrigatório: defina `SEMRASTRO_TOKEN` ou copie o token mostrado no log e cole no campo **Token** da página. Com GPU NVIDIA e o NVIDIA Container Toolkit:

```bash
docker compose --profile gpu up --build semrastro-gpu
```

A versão com GPU fica em `http://127.0.0.1:8001`. As duas portas só aceitam conexões do próprio computador.

### Para desenvolvimento

```bash
uv sync --locked --all-extras
```

## Uso

### App no navegador

```bash
.venv/bin/semrastro-app
```

O comando escolhe uma porta livre, mostra `Sem-Rastro pronto em http://127.0.0.1:8000/` e abre o navegador. Arraste as imagens, escolha **Completo** (metadados, C2PA e marcas d'água) ou **Rápido** (só metadados e C2PA) e baixe os PNGs limpos ou o ZIP. Cada arquivo mostra o C2PA original, o que sobrou na saída, SSIM, LPIPS e o relatório JSON completo.

### Linha de comando: imagens

```bash
.venv/bin/semrastro minhas-imagens/ saida/ --completo
```

```text
foto.png -> foto.png | SSIM 0.9716 | LPIPS 0.0052 | estrutura PNG validada | TrustMark nao_detectado | DWT nao_detectado | processado_sem_confirmacao
  C2PA original: OpenAI OpCo, LLC (trainedAlgorithmicMedia) -> removido
```

Sem `--completo`, roda ruído leve e limpeza de metadados. Para só metadados e C2PA, sem alterar os pixels, use `--etapas metadados`. A pasta de saída precisa ser nova ou vazia; `--novo-lote` cria uma subpasta a cada execução. Cada lote grava `relatorio.json` e `resumo.json`, que guardam os nomes originais e a proveniência: entregue só as imagens. `--nomes-neutros` troca todos os nomes de saída.

O estado `processado_sem_confirmacao` significa que nenhum leitor disponível encontrou marca na saída. Marcas fora do alcance desses leitores podem continuar lá.

### Linha de comando: marcas d'água em vídeo

```bash
.venv/bin/semrastro-video videos/ saida/
```

Cada vídeo sai em MP4 (H.264 e AAC), com lado maior de até 1.024 pixels, a mesma quantidade de quadros e sem metadados. Numa RTX 5070 leva cerca de 0,4 s por quadro em 960x540: um clipe de 10 s a 24 fps leva perto de 1,6 minuto. `--rapido` limpa só os metadados, sem mexer nos pixels. Opções e limites: [docs/operacao.md](docs/operacao.md#vídeo).

### Linha de comando: metadados de vídeo, áudio e documentos

```bash
.venv/bin/semrastro-meta arquivos/ saida/
```

Aceita MP4, MOV, M4A, WebM, MKV, AVI, MP3, WAV, OGG, FLAC, PDF, DOCX, XLSX e PPTX. Remuxa a mídia sem recodificar (use `--recodificar` se algum rastro sobrar) e relê cada arquivo para listar o que restou. Termina com código 0 quando tudo saiu limpo, 1 quando sobrou algum rastro ou algum arquivo falhou e 2 em erro de uso (entrada ou saída inválidas). No Office, as revisões controladas são aceitas e os comentários saem; em vídeo, as legendas são descartadas (`--manter-legendas` preserva).

### API

```bash
.venv/bin/uvicorn semrastro.api:app --host 127.0.0.1 --port 8000
```

| Rota | Função |
|---|---|
| `GET /` | App web |
| `GET /saude` | Versão, GPU disponível, modos e limites |
| `GET /plugins` | Etapas disponíveis |
| `POST /limpar` | Multipart com `arquivo` (obrigatório), `etapas` e `modelo`; devolve `relatorio` e `imagem_png_base64` |

Sem o campo `etapas`, a API usa `ruido_camera,metadados`; a página envia `dessincronizar,cego,metadados` no modo completo e `metadados` no rápido. Sem token, a API só aceita endereços locais e recusa envios vindos de outros sites (proteção contra CSRF e DNS rebinding). Limites, estados e formatos: [docs/operacao.md](docs/operacao.md).

## Configuração

| Opção | Padrão | Descrição |
|---|---|---|
| `--etapas` | `ruido_camera,metadados` | Etapas separadas por vírgula. A limpeza de metadados sempre roda por último. |
| `--completo` | Desligado | Dessincronização, regeneração cega e verificação final. |
| `--nomes-neutros` | Desligado | Troca todos os nomes de saída por nomes numerados. |
| `--modelo` | `stabilityai/sd-turbo` | Modelo cadastrado para a regeneração. |
| `semrastro-app --porta` | `8000` | Porta inicial; se ocupada, tenta as seguintes. |
| `semrastro-app --host` | `127.0.0.1` | Fora do localhost, exige `SEMRASTRO_TOKEN`. |
| `SEMRASTRO_TOKEN` | Ausente | Token exigido nos envios (cabeçalho `Authorization: Bearer`). |
| `SEMRASTRO_HOSTS` | Ausente | Apelidos extras do próprio computador aceitos sem token, separados por vírgula (por exemplo, um nome no `/etc/hosts` que aponta para `127.0.0.1`). Acesso de outra máquina, por proxy ou túnel exige `SEMRASTRO_TOKEN`. |
| `SEMRASTRO_MODELOS` | `{}` | JSON que mapeia modelos permitidos para revisões Git fixas. |

## Testes

```bash
.venv/bin/python -m pytest -q
```

A suíte roda em CPU e sem baixar o modelo de difusão, a cada push e pull request no ramo `main` pelo GitHub Actions (ruff e pytest). O marcador `modelo` identifica os testes que precisam de pesos (hoje, o LPIPS real em `tests/test_lpips_real.py`), pulados quando eles faltam. A prova de marcas d'água fica em `bateria/` e é descrita em [docs/avaliacao.md](docs/avaliacao.md#reprodução).

## Estrutura do projeto

```text
semrastro/
├── plugins/           # etapas: dessincronizar, cego, regeneracao, ruido_camera, metadados
├── detectores/        # proveniência, C2PA, metadados, leitores de marca e qualidade
├── pipeline.py        # orquestra as etapas e a verificação final
├── video.py           # semrastro-video: marcas d'água em vídeo
├── outros_formatos.py # metadados de vídeo, áudio, PDF e Office
├── pagina.py          # app web (HTML, CSS e JS sem dependências externas)
├── api.py             # FastAPI
├── app.py             # semrastro-app
├── cli.py             # semrastro
└── cli_meta.py        # semrastro-meta
scripts/               # iniciar.sh, iniciar.ps1, iniciar.bat
notebooks/             # notebook do Google Colab
bateria/               # provas de remoção de marcas
docs/                  # operação, avaliação e imagens
tests/                 # testes automatizados
Dockerfile, docker-compose.yml
```

## Solução de problemas

| Sintoma | Causa provável | Correção |
|---|---|---|
| Modo completo muito lento | Sem GPU NVIDIA | Use o Colab com GPU T4 ou o modo rápido. |
| HTTP 401 na página | API com `SEMRASTRO_TOKEN` | Cole o token no campo **Token**. |
| HTTP 403 na página | Acesso por um nome que não é local, ou envio vindo de outro site | Use `127.0.0.1`; de outra máquina, defina `SEMRASTRO_TOKEN`. |
| HTTP 429 em lotes grandes | Cota de 30 envios por minuto com token | A página tenta de novo sozinha; o lote só fica mais lento. |
| HTTP 503 | Dependência ausente ou leitura inconclusiva | Confira `GET /saude` e o relatório. |
| Memória de GPU insuficiente | Outro programa usando a GPU | Feche o outro programa ou espere e tente de novo. |
| `semrastro-meta` ou `semrastro-video` recusa vídeo | `ffmpeg` não instalado | Instale o `ffmpeg` pelo gerenciador de pacotes. |
| Destino ocupado | Pasta de saída com arquivos | Use `--novo-lote` ou outra pasta. |

## Equipe

Desenvolvido por Victor Colombo e equipe para um hackathon entre universidades.

## Licença

[MIT](LICENSE). Os modelos e conjuntos de dados externos têm termos próprios.
