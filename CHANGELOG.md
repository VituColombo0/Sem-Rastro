# Registro de mudanças

Todas as mudanças relevantes do Sem-Rastro ficam registradas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto
usa [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [0.5.0] - 2026-12-22

### Adicionado

- App web (`semrastro-app`): arrastar e soltar ou colar várias imagens, fila com progresso,
  comparador antes/depois com divisória (mouse e teclado), cartões de C2PA, metadados,
  SSIM, LPIPS e marcas na saída, relatório JSON e download em ZIP. Funciona em telas de
  celular.
- Relatório de proveniência do original: assinante, gerador e tipo de fonte IPTC declarados
  no C2PA (por exemplo `OpenAI OpCo, LLC` / `trainedAlgorithmicMedia` e `Google LLC` /
  `algorithmicallyEnhanced`), também na CLI e na API (`POST /limpar`: `proveniencia_original` e `c2pa_entrada`).
- `semrastro-meta`: limpeza de metadados e C2PA de vídeo e áudio (remux com ffmpeg, sem
  recodificar), PDF e documentos do Office. O `pypdf` passa a ser dependência básica, então PDF
  funciona em qualquer forma de instalação.
- Formas de usar sem montar ambiente: scripts `iniciar.sh`, `iniciar.ps1` e `iniciar.bat`
  (com `--leve`), `Dockerfile` e `docker-compose.yml` (perfil `gpu`) e notebook do Google
  Colab com token gerado por sessão.
- Integração contínua no GitHub Actions: ruff e a suíte do pytest em CPU, sem baixar
  modelos, com ffmpeg instalado no runner. Dependabot mensal para as actions.
- Marcadores de teste `gpu` e `modelo`.
- Página de demonstração e medição com detectores de estilo de IA.

### Segurança

- A leitura de C2PA nunca busca manifesto remoto nem consulta OCSP, em nenhum caminho
  (API, CLI e `semrastro-meta`), sem volta para a leitura padrão.
- Sem token, a API só aceita hosts locais e recusa `POST` vindo de outro site (CSRF e DNS
  rebinding). Página com Content-Security-Policy e cabeçalhos `nosniff`,
  `no-referrer` e `same-origin`.
- Nomes usados no ZIP gerado pela página são saneados (sem barras, `:` ou controles).
- `semrastro-meta` limita partes XML do Office a 32 MiB e escapa caracteres de controle
  no terminal.
- Scripts de início baixam o instalador do uv em versão fixa, por URL HTTPS (o `iniciar.sh` também recusa redirecionamento para HTTP).

### Verificado

- 450 testes passando; instalação do zero com `iniciar.sh --leve`, imagem Docker com token
  e notebook executado fora do Colab.
- Ponta a ponta na GPU com 10 imagens reais do ChatGPT e do Gemini: C2PA removido em 9 de
  9, nenhum metadado nem marca TrustMark/DWT lida na saída, SSIM 0,88 a 0,99 e LPIPS 0,004
  a 0,089 no modo completo.
- Não testados: Windows e macOS, o Colab real, Docker com GPU.

## [0.4.0] - 2026-12-22

### Adicionado

- Plugin `dessincronizar` no modo completo: microrrotação, zoom e deslocamento sorteados a
  partir do conteúdo, sem gravar os valores usados.
- Prova com famílias de marca d'água fora da calibração: DWT-DCT e espalhamento espectral
  (`bateria/espectro.py`), nunca usadas para ajustar o pipeline.

### Alterado

- A prova separa as reprovações causadas apenas por alarme falso do leitor.
- Resultado registrado: marca inserida removida em 106 de 106 entradas válidas, em seis
  famílias.

## [0.3.0] a [0.3.12] - 2026-12-20 a 2026-12-21

### Adicionado

- Modo cego (0.3.0): processa a imagem sem consultar detectores para escolher a saída e
  mede a fidelidade com LPIPS, em prova de marcas separada.
- Composição multiescala com limites estritos de SSIM e LPIPS (0.3.1) e combinação do guia
  determinístico do VAE com a difusão (0.3.2).
- Rastreamento, na prova, de sinais que aparecem só na saída (0.3.3).
- Validação do TrustMark Q em CPU e GPU e registro de regressão com 757 entradas válidas
  (0.3.6); comparação de CPU e GPU na mesma prova (0.3.11).

### Alterado

- Sucessivos ajustes finos do modo cego (0.3.3 a 0.3.12): tons pelo contraste da entrada,
  correção de cor conforme a textura, moderação de detalhe em alto contraste, refinamento
  por distância perceptual, preservação de áreas lisas e da luminância em cenas
  texturizadas. Na 0.3.12 a correção final só é aceita com ganho simultâneo de SSIM e
  LPIPS.

## [0.1.0] - 2026-12-20

Versão gravada no `pyproject.toml` desde a estrutura inicial até o modo cego (que já saiu
como 0.3.0; não houve 0.2.0).

### Adicionado

- Estrutura inicial: pipeline com plugins, CLI `semrastro`, API FastAPI e testes.
- Bateria de testes com marca d'água DWT-DCT (dwtDctSvd) e geração de imagens.
- Limpeza de metadados sempre na última etapa do pipeline.
- Regeneração com força padrão de 0.12.
- Detectores de C2PA e de imagem gerada por IA; bateria com arquivos reais.
- Modo garantido, leitura de TrustMark, suporte a HEIC, WEBP e TIFF, rotação pelo EXIF e
  verificação do arquivo final.
- Regeneração com VAE em blocos (`vae.enable_tiling()`) e limite de tamanho (`max_lado`).
- README com resultados de C2PA, do conjunto de imagens reais e das duas marcas d'água.

[0.5.0]: https://github.com/VituColombo0/Sem-Rastro/compare/46dd05f...HEAD
[0.4.0]: https://github.com/VituColombo0/Sem-Rastro/compare/73be6ce...46dd05f
[0.3.0]: https://github.com/VituColombo0/Sem-Rastro/compare/5f5d981...73be6ce
[0.1.0]: https://github.com/VituColombo0/Sem-Rastro/commits/5f5d981
