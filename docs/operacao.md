# Operação do Sem-Rastro

## Modos e formatos

O padrão aplica ruído leve com semente sorteada e remove os metadados no fim. A etapa `metadados` isolada preserva os pixels da referência, que já inclui a rotação da câmera e a conversão de perfil para sRGB. Com `--completo`, a CLI ativa `dessincronizar,cego,metadados`, as mesmas etapas do modo completo da página. Na API, um `POST /limpar` sem o campo `etapas` usa o padrão `ruido_camera,metadados`. Os nomes antigos `verificado` e `garantido` são aliases de `cego`.

O programa aceita entradas estáticas JPEG, PNG, WebP, HEIC, HEIF, TIFF, BMP e GIF. Para documentos com várias páginas ou animações, exporte cada quadro separadamente. A CLI aceita até 24 milhões de pixels e lado máximo de 16.384. O processamento visual precisa de dados de oito bits. O modo de metadados também aceita cinza de 16 bits sem perfil ou transparência. O redimensionamento interno da difusão precisa deixar pelo menos oito pixels em cada lado. O canal alfa é preservado. O SSIM considera alfa quando presente e o LPIPS mede RGB.

A entrada e a saída não podem se sobrepor. A gravação exige um sistema de arquivos com suporte a links físicos. O percurso conserva subpastas e extensões de origem, por exemplo, `a/foto.jpg.png` e `b/foto.png`. O programa recusa colisões antes de iniciar o lote. Use `--novo-lote` para processar de novo sem trocar o diretório principal. A CLI recusa um link simbólico como destino e exige a criação exclusiva da nova subpasta.

### Sementes

As etapas `ruido_camera`, `regeneracao` e `cego` sorteiam uma semente secreta a cada execução, e o relatório mostra `semente: null`. Com uma semente fixa e pública, quem conhece o programa poderia recriar o ruído. A mesma entrada gera, portanto, saídas diferentes. Para repetir um ensaio, passe a semente em `parametros`, por exemplo `{"cego": {"semente": 7}}` ou `{"ruido_camera": {"semente": 7}}`, em `semrastro.pipeline.executar`.

### Nomes de arquivo

O nome também é rastro. Na CLI, arquivos com nome de gerador (como `ChatGPT Image....png`) saem como `imagem-0001.png`; `--nomes-neutros` troca todos. O `semrastro-meta` e o `semrastro-video` fazem o mesmo com `arquivo-0001.ext` e `video-0001.mp4`, inclusive em nomes de pasta. No app, os downloads são `imagem-001.png` e o ZIP traz só as imagens; os relatórios têm um botão próprio. `relatorio.json` e `resumo.json` guardam os nomes originais e a proveniência: entregue só as imagens.

## Limites do modo completo

A versão 0.3.12 exige SSIM acima de 0,85 e LPIPS abaixo de 0,10. Os limites são estritos. O campo `guia_vae` registra se o modo cego também usou a reconstrução determinística do autoencoder do SD-Turbo. Os demais modelos cadastrados usam a composição anterior. Em `etapas`, o elemento `cego` registra o `perfil` de composição, o índice da proposta selecionada e as medições em `tentativas`.

Nos perfis com guia, `contraste_luma` registra o desvio padrão da luminância e `textura_luma` mede a variação entre vizinhos. O primeiro perfil reduz `ganho_detalhe` de 0,72 até 0,68 conforme o contraste vai de 56 a 72 níveis. O campo `ganho_tons` indica a intensidade aplicada aos tons. Abaixo de seis níveis de textura, a primeira tentativa redistribui parte de `ganho_cor_fina` para `ganho_cor`. A transição é cúbica entre quatro e seis níveis. Se a proposta falhar nos limites de qualidade, o programa tenta o mesmo perfil sem a redistribuição e depois os demais perfis.

Se os perfis até o limite de sete níveis não atenderem às metas, há uma tentativa adicional antes dos perfis mais fracos. Ela calcula a cor de fundo com um filtro gaussiano mais local, com `sigma_cor` de 2,5 pixels em vez de 4. A tentativa usa limite de cor de oito níveis e ganho de detalhe de 0,06. O relatório distingue os dois perfis de oito níveis pelo valor de `sigma_cor`. Se a tentativa falhar, continuam disponíveis os perfis de cinco, três e um nível.

Com o guia VAE, o primeiro perfil aprovado pode receber um refinamento quando o limite de cor é de pelo menos 14 níveis. Para calcular a atenuação de base, o plugin escolhe a maior entre duas reduções da correção. A primeira diminui gradualmente quando o LPIPS passa de 0,055 e chega a zero em 0,06. A segunda tenta ampliar a margem de qualidade quando o SSIM está entre 0,85 e 0,855. Essa segunda opção também vale para LPIPS acima de 0,06. O contraste reduz a atenuação de base gradualmente entre 60 e 72 níveis, até chegar a zero.

O perfil de 22 níveis considera três situações.

- Com `ganho_cor` igual a 1, a primeira parcela cresce de zero até 0,4% entre SSIM de 0,885 e 0,890, usando uma potência de 1,5. Para a segunda parcela, o plugin interpola entre a transição linear de SSIM de 0,900 a 0,910 e a transição quadrática de 0,895 a 0,900. A antecipação ganha peso entre LPIPS de 0,035 e 0,040. O perfil com reforço de cor em áreas lisas mantém as duas transições lineares.
- A atenuação se aproxima de 1,6% conforme a textura aumenta de 12 a 16 níveis ou o contraste aumenta de 96 a 112. Prevalece a transição mais avançada. O peso cresce entre LPIPS de 0,035 e 0,040.
- Quando o LPIPS passa de 0,080, o plugin também considera uma redução que cresce até 1,2% em 0,090. Prevalece a maior entre essa redução e a já calculada para a cena.

As duas últimas medidas ganham peso conforme o SSIM aumenta de 0,855 a 0,860. A atenuação global permanece limitada a 1,8%. O programa tenta essa atenuação global no máximo uma vez, sem repetir a difusão.

A partir de seis níveis de textura, o plugin também pode reduzir a correção em até 1,2%. O peso cresce até sete níveis. Nos perfis de 14 e 18 níveis, essa reserva ajuda quando o SSIM se aproxima do piso em cenas de textura moderada. No de 22 níveis, ela atende cenas com contraste abaixo de 36 e LPIPS acima de 0,05. Vale a maior redução aplicável, sem somar as margens.

Durante esse refinamento, o perfil de 22 níveis também pode preservar mais luminosidade da entrada. O campo `atenuacao_luma` registra a fração retirada da correção de detalhe e tons antes de aplicar a atenuação global. A redução chega a 15% quando o contraste é 64, a textura é de pelo menos 16 níveis e o SSIM é de até 0,89. Ela cai a zero nos extremos de contraste de 56 e 72, em texturas de até 12 níveis ou com SSIM de pelo menos 0,90. A parte cromática recebe apenas a atenuação global.

O campo `atenuacao` registra a fração retirada da correção global antes do arredondamento. Por exemplo, `0.004` reduz a correção em 0,4%. O relatório guarda as medições em `tentativas`.

### Ajuste final da versão 0.3.12

Quando o perfil `multiescala_vae` já atinge as metas e ambos os lados medem entre 256 e 1.024 pixels, o modo cego pode avaliar uma última correção. O ponto de partida é a proposta selecionada até aqui, já arredondada para oito bits. O programa calcula a diferença de cada canal em relação à entrada e separa sua luminância e sua cor. A seleção usa o contraste, a textura, o limite de cor, o SSIM e o LPIPS. O mesmo código atende à CPU e à GPU.

- `ajuste_final.luma` e `ajuste_final.cor` indicam percentuais sobre a diferença. Valores negativos reduzem a diferença e valores positivos a reforçam.
- `ajuste_final.sigma_luma` maior que zero restringe a correção de luminância aos detalhes. `ajuste_final.sigma_cor` maior que zero seleciona a variação suave de cor e só se aplica se `textura_luma` for no máximo 10. Ambos os desvios são expressos em pixels.
- `indice_base` identifica a tentativa usada como referência. O campo `indice_selecionado` de `cego` identifica a imagem entregue. Os índices começam em zero.

O programa mantém a proposta anterior se o SSIM não subir, se o LPIPS não cair ou se qualquer meta deixar de ser atendida. Uma tentativa rejeitada fica em `tentativas`. Quando a etapa aceita a correção, o campo `perfil` também contém `ajuste_final`. A difusão ocorre uma só vez. Os leitores examinam o PNG em memória depois da escolha dos pixels.

O campo `peso` é nulo na composição multiescala e só se aplica à interpolação uniforme. Consulte o [protocolo de avaliação](avaliacao.md) para a comparação com a versão anterior.

## Vídeo

O `semrastro-video` decodifica o vídeo quadro a quadro com o ffmpeg, sem guardá-lo inteiro na memória, e aplica a cada quadro a mesma dessincronização geométrica e a mesma semente de difusão, sorteadas uma vez por vídeo. O resultado é codificado em H.264 (CRF 18) com áudio AAC e passa pela limpeza de metadados.

- A regeneração usa força 0,2 e lado máximo de 1.024 pixels. Vídeos maiores saem reduzidos.
- O limite padrão é de 600 segundos, conferido também na contagem de quadros. `--max-duracao` altera.
- `--suavizar` diminui a cintilação em áreas paradas, mas a marca volta a ser legível nas medições. Fica desligado por padrão.
- O áudio só é recodificado. Marcas d'água de áudio não são tratadas.
- Vídeos HDR ou de 10 bits saem em 8 bits BT.709, sem mapeamento de tons. Legendas são descartadas.
- O SSIM do relatório compara cada quadro com a referência já dessincronizada, antes da compressão.

Os números estão na [avaliação](avaliacao.md#versão-060-auditoria-e-vídeo).

## Vídeo, áudio e documentos sem tocar no conteúdo

O `semrastro-meta` também limpa o que fica dentro dos arquivos:

- **Office:** aceita as revisões controladas (inserções ficam, exclusões somem), remove comentários, autores, `rsid`, `customXml`, caminhos locais e modelos anexados, e limpa imagens, vídeos e áudios embutidos.
- **PDF:** remove Info, XMP, PieceInfo, autor e datas das anotações, JavaScript e o EXIF de JPEGs embutidos, sem recomprimir as imagens. O texto das anotações continua.
- **Mídia:** remove SEI do codificador (também em `hvcC`), etiquetas APEv2, ID3v1 e Lyrics3 no fim do MP3 e, por padrão, as legendas, onde drones e câmeras gravam GPS. `--manter-legendas` preserva as faixas.

Depois de gravar, o programa procura assinaturas binárias de C2PA, EXIF, XMP e codificador no arquivo final. Se alguma sobrar, `ok` é falso e o comando termina com código 1. O relatório lista só os nomes dos campos removidos; `--com-valores` inclui o conteúdo.

## Leitura do resultado

`arquivo_final.limpo` se refere à estrutura do PNG. A verificação confere assinatura, dimensão decodificável, CRC, blocos IHDR, IDAT e IEND, metadados e presença de manifesto C2PA. Não autentica a assinatura de uma credencial. Quando os pixels coincidem, o PSNR é nulo e `pixels_identicos` vale verdadeiro. Imagens com lado menor que três não têm SSIM calculado.

| Estado | Interpretação |
|---|---|
| `ok` | Fluxo comum concluído. Verifique quais medições foram feitas. |
| `processado_sem_confirmacao` | O modo completo alterou pixels e atingiu a meta de qualidade. Nenhum leitor aplicável sinalizou. Uma marca fora do escopo pode ter permanecido. |
| `sem_alteracao` | A transformação devolveu os mesmos pixels. |
| `sinal_detectado` | Pelo menos um leitor sinalizou o PNG final. |
| `qualidade_abaixo_meta` | A saída não alcançou a meta. O relatório conserva a tentativa e a medição. |
| `inconclusivo` | Ocorreu falha ou indisponibilidade de um leitor. |
| `erro` | Um item do lote falhou. Os demais continuam. |

A chave `remocao_confirmada` no modo completo é nula. A validação de uma mensagem específica exige uma prova separada. Os leitores operacionais são TrustMark Q e DWT-DCT-SVD com o texto conhecido de desenvolvimento. A leitura DWT aparece como não aplicável abaixo de 65.536 pixels ou com lado menor que oito. Consulte sempre `qualidade.atingiu_meta`, inclusive quando o estado já sinalizar outra pendência.

Na GPU, `trustmark_final.leituras` registra a leitura principal e uma segunda leitura na CPU. Qualquer positivo sinaliza o PNG. No processamento restrito à CPU há uma única leitura operacional. A prova pareada repete a avaliação nos dois dispositivos. Uma leitura inválida impede a aprovação. O DWT também sinaliza uma mensagem invertida quando a correspondência é de até 15%.

O verificador de PNG confere as dimensões, a sequência dos blocos, os CRCs e o fluxo zlib completo, incluindo o tamanho esperado dos dados de imagem. O contrato de saída exige PNG estático sem entrelaçamento. O indicador `arquivo_final.limpo` se refere à estrutura do arquivo.

A CLI retorna 0 para lote concluído, inclusive os processados sem confirmação, 1 para erros por arquivo, 2 para entrada, destino, lote vazio ou falha de relatório e 3 para pendências de verificação ou qualidade. O resumo discrimina as saídas sem confirmação.

## API e modelos

O campo `modelo` do formulário e a opção `--modelo` aceitam somente modelos cadastrados. A variável de ambiente `SEMRASTRO_MODELOS` recebe um objeto JSON que mapeia nomes no formato `organização/modelo` para revisões Git de 40 caracteres hexadecimais. O padrão SD-Turbo tem revisão fixa. A compatibilidade de outros modelos com img2img, pesos Safetensors e VAE precisa ser validada pelo administrador. O servidor não aceita caminhos arbitrários de clientes.

A API devolve `relatorio` e `imagem_png_base64`. Respostas 4xx sinalizam erros de entrada, autenticação, limites ou fila cheia. Uma leitura inconclusiva ou um erro interno de carregamento do modelo gera 503 sem imagem. Use o tipo `multipart/form-data` com o delimitador definido pelo cliente. O envio é local por padrão. Para acesso compartilhado, defina `SEMRASTRO_TOKEN`, use o esquema Bearer no cabeçalho de autorização e proteja a conexão no proxy de entrada. Não grave credenciais no repositório.

Use um processo por GPU. Cada processo recebe até três trabalhos, executa um por vez e aplica cota de 30 uploads autenticados por minuto. São aceitos 12 MiB de arquivo com até 64 KiB de envelope, oito milhões de pixels e um quadro. O envio tem prazo de 15 segundos e a espera pela tarefa de 90 segundos. Após expirar, uma rotina nativa em curso ainda pode terminar e mantém sua vaga até lá.

## Segurança da API local

- **Sem token**, a API só responde a nomes de host locais (`localhost`, `127.0.0.1`, `::1`, `*.localhost`) e aos nomes listados em `SEMRASTRO_HOSTS`, separados por vírgula. Isso bloqueia o DNS rebinding. No Google Colab (variável `COLAB_RELEASE_TAG`) a checagem de host é desligada, porque o Host é o do proxy do Colab; por isso o notebook sempre cria um token próprio da sessão. Um `*` em `SEMRASTRO_HOSTS` também desliga a checagem e só deve ser usado junto com `SEMRASTRO_TOKEN`. Sem token, o `POST /limpar` continua aceitando só clientes `127.0.0.1` ou `::1`, mesmo com nomes extras em `SEMRASTRO_HOSTS`. Atrás de um proxy reverso ou túnel, todos os clientes chegam como `127.0.0.1`: nesse caso defina sempre `SEMRASTRO_TOKEN`.
- **Envios de outros sites** são recusados com 403: `POST` com `Sec-Fetch-Site` diferente de `same-origin`/`none` ou, em navegadores que não mandam esse cabeçalho, com `Origin` diferente do host (inclusive `Origin: null`). Isso impede que uma página aberta no navegador mande imagens para a API local (CSRF).
- **Com `SEMRASTRO_TOKEN`**, todo envio exige `Authorization: Bearer <token>`, e vale a cota de 30 envios por minuto. A página repete o envio sozinha quando recebe 429.
- A página é servida com `Content-Security-Policy` restrita (script embutido só por hash, `connect-src 'self'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` e `Cross-Origin-Resource-Policy: same-origin`. Todo texto vindo do usuário ou do arquivo é inserido como texto, nunca como HTML.
- O C2PA é lido sem rede (sem manifesto remoto e sem OCSP) na API, na CLI e no `semrastro-meta`. Um arquivo preparado não consegue fazer o servidor acessar uma URL externa nem revelar o IP de quem o limpa.
- O `semrastro-meta` chama o `ffmpeg` com argumentos em lista, `-protocol_whitelist file` e prazo; recusa links simbólicos; limita as partes XML de documentos Office a 32 MiB, contra bombas de descompressão; e escapa caracteres de controle antes de imprimir nomes e etiquetas no terminal.
- O contêiner Docker roda com usuário sem privilégios, gera um token quando nenhum é definido e publica a porta só em `127.0.0.1`.

## Referências anteriores

Os exemplos de [C2PA](https://c2pa.org/public-testfiles) e as imagens rotuladas do [conjunto de referência](https://huggingface.co/datasets/julienlucas/midjourney-dalle-sd-nanobananapro-dataset) são entradas externas. O script `bateria/arquivos_reais.py` mede manifestos e transições do classificador. O limiar de classificação é superior a 0,5. Os resultados históricos da versão 0.2.1, incluindo 20 de 20 amostras conhecidas, não são uma estimativa de generalização. Veja o [protocolo independente](avaliacao.md).
