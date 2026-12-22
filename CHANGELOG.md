# Registro de mudanças

Todas as mudanças relevantes do Sem-Rastro ficam registradas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto
usa [Versionamento Semântico](https://semver.org/lang/pt-BR/). Itens marcados com
"(a confirmar)" foram desenvolvidos em paralelo nesta rodada e não foram verificados por
quem escreveu esta seção; confira antes de publicar a versão.

## [0.5.0] - 2026-12-22

### Adicionado

- Integração contínua no GitHub Actions (`.github/workflows/testes.yml`): ruff (lint e
  formatação) e a suíte inteira do pytest a cada push e pull request para `main`, em CPU,
  sem rede para modelos (`HF_HUB_OFFLINE=1`) e com dependências travadas pelo `uv.lock`.
  O torch entra na variante CPU (~220 MB em vez de ~3 GB das rodas CUDA). Os passos do
  workflow foram reproduzidos localmente em ambiente limpo (305 testes passando); a
  execução no próprio GitHub ainda não foi vista.
- Dependabot mensal para as versões das actions usadas na CI.
- Marcadores de teste `gpu` e `modelo` (em `tests/conftest.py`), pulados automaticamente
  quando não há GPU CUDA ou quando os modelos estão indisponíveis (`HF_HUB_OFFLINE=1` ou
  `SEMRASTRO_SEM_MODELOS=1`). Nenhum teste atual depende deles.
- Página de demonstração e medição com detectores de estilo de IA.
- Relatório de proveniência: assinante, gerador e tipo de fonte declarados no C2PA
  original, antes da limpeza (a confirmar).
- App web com processamento em lote, arrastar e soltar, comparador antes/depois e
  download em ZIP (a confirmar).
- Comando `semrastro-app`, scripts de inicialização, imagem Docker e notebook do Google
  Colab para usar sem instalar nada localmente (a confirmar).
- Limpeza de metadados de vídeo, áudio e documentos, com o comando `semrastro-meta`
  (a confirmar).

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

## [0.2.0] - 2026-12-20

Marco retroativo: o número 0.2.0 nunca foi gravado no `pyproject.toml` (que pulou de
0.1.0 para 0.3.0). Agrupa as mudanças entre a estrutura inicial e o modo cego.

### Adicionado

- Detectores de C2PA e de imagem gerada por IA; bateria com arquivos reais.
- Modo garantido, leitura de TrustMark, suporte a HEIC, WEBP e TIFF, rotação pelo EXIF e
  verificação do arquivo final.

### Alterado

- Regeneração com VAE em blocos (`vae.enable_tiling()`) e limite de tamanho (`max_lado`).
- README com resultados de C2PA, do conjunto de imagens reais e das duas marcas d'água.

## [0.1.0] - 2026-12-20

### Adicionado

- Estrutura inicial: pipeline com plugins, CLI `semrastro`, API FastAPI e testes.
- Bateria de testes com marca d'água DWT-DCT (dwtDctSvd) e geração de imagens.
- Limpeza de metadados sempre na última etapa do pipeline.
- Regeneração com força padrão de 0.12.

[0.5.0]: https://github.com/VituColombo0/Sem-Rastro/compare/46dd05f...HEAD
[0.4.0]: https://github.com/VituColombo0/Sem-Rastro/compare/73be6ce...46dd05f
[0.3.0]: https://github.com/VituColombo0/Sem-Rastro/compare/5f5d981...73be6ce
[0.2.0]: https://github.com/VituColombo0/Sem-Rastro/compare/c3599de...5f5d981
[0.1.0]: https://github.com/VituColombo0/Sem-Rastro/commit/c3599de
