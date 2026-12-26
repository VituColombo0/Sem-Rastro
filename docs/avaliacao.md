# Prova independente e fidelidade visual

## Versão 0.6.0: auditoria e vídeo

### Correções às versões anteriores

A auditoria de 26/12/2026 reviu como as provas foram feitas. Os números abaixo continuam os medidos; o que muda é o que eles permitem concluir.

- **Geometria reversível.** Os leitores das provas leem a imagem na posição em que ela chega. Um leitor que testa rotações e escalas da faixa publicada pode realinhar a marca. Isso foi medido, e a marca espectral volta a ser lida (tabela abaixo).
- **Marca espectral não era desconhecida.** Ela orientou a criação da dessincronização na 0.4.0, avaliada nas mesmas fontes.
- **As "20 fontes novas" da 0.4.0** já apareciam no histórico de calibração. Não são uma prova independente.
- **DWT-DCT** tem só 6 entradas válidas, pouco para estimar uma taxa.
- **Limiar de 85% dos bits** separa "lida" de "não lida". Ficar abaixo dele não prova ausência: um teste estatístico pode detectar a marca com menos bits.
- **SSIM e LPIPS** comparam a saída com a imagem já girada e ampliada, não com o arquivo enviado.
- **O ensaio com ChatGPT e Gemini** usa imagens da equipe que não estão no repositório, então terceiros não podem repeti-lo com os mesmos arquivos.

### Leitor que desfaz a geometria

Seis fotos de exemplo do scikit-image, recortadas em 512x512, receberam uma marca de 32 bits, passaram pelo modo completo na CPU (SSIM de 0,857 a 0,903, LPIPS até 0,069) e foram lidas em 3.169 combinações de ângulo, zoom e deslocamento da faixa publicada (`bateria/ressincronizar.py`). O limiar é o maior acerto obtido em seis imagens sem marca, processadas do mesmo jeito, contra 20 mensagens aleatórias cada.

| Marca | Bits na posição original | Melhor leitura na busca | Limiar sem marca | Detectadas |
|---|---:|---:|---:|---:|
| Espalhamento espectral | 14 a 20 de 32 | 32 de 32 em todas | 29 | **6 de 6** |
| DWT-DCT | 14 a 21 de 32 | 17 a 23 de 32 | 25 | 0 de 6 |

A marca espectral, portanto, não é apagada: fica fora de posição. Um leitor comum não a encontra, mas quem conhece a chave da marca e testa as transformações a recupera por inteiro. As demais famílias da prova não foram medidas com esse leitor.

### Foto editada por IA

Doze arquivos que simulam fotos editadas por IA, com C2PA de teste, metadados de gerador e marcas inseridas, no modo completo (`python -m bateria.foto_editada`).

| Medida | Resultado |
|---|---:|
| Arquivos sem C2PA, assinatura ou metadado na saída | 12 de 12 |
| Marcas inseridas que o leitor ainda encontrou | 0 de 3 |
| SSIM | 0,851 a 0,930 |
| LPIPS | 0,072 a 0,095 |

O modo rápido remove metadados e C2PA, mas não toca na marca d'água.

### Vídeo

Um clipe de 72 quadros em 960x540, marcado com Video Seal e PixelSeal (256 bits, limiar de detecção perto de 64% dos bits), processado numa RTX 5070 (`python -m bateria.video_seal`).

| Marca | Bits antes | Bits depois | Sem marca, depois | SSIM | Tempo por quadro |
|---|---:|---:|---:|---:|---:|
| Video Seal | 100% | 55,5% | 49,2% | 0,868 | 0,40 s |
| PixelSeal | 99,6% | 60,9% | 62,5% | 0,866 | 0,40 s |

Vídeos sem marca leem entre 49% e 62% por acaso. Repetições com Video Seal deram 55,9%, 57,4%, 59,0% e 62,9%. Com `--suavizar`, 62,1%, 65,6% e 70,3%, ou seja, a marca volta a ser detectável. Só recomprimir (CRF 28) deixa 91%, e só mudar a geometria, 99%.

Limites: um único clipe, dois detectores abertos e margem pequena até o limiar. SynthID para vídeo não tem leitor público. Marcas d'água de áudio não são tratadas.

## Versão 0.5.0: imagens reais do ChatGPT e do Gemini

Ensaio de 22/12/2026, ponta a ponta pelo app web (`POST /limpar`), numa máquina com RTX 5070.

### Material

Dez imagens geradas pela equipe e baixadas pelo botão de download de cada serviço, sem edição: cinco do ChatGPT e cinco do Gemini, variando entre fotorrealistas, cenas com muito detalhe, cor chapada e texto escrito. As imagens não estão no repositório.

### Critério

- **C2PA:** leitor oficial `c2pa-python`, sem rede (sem manifesto remoto e sem OCSP), antes e depois.
- **Metadados:** EXIF, XMP, IPTC e textos PNG pela verificação byte a byte do pipeline.
- **Marcas:** leitores TrustMark e DWT do pipeline na saída.
- **Qualidade:** SSIM e LPIPS contra a entrada, com a geometria compensada.
- **Estilo de IA:** classificadores abertos `haywoodsloan/ai-image-detector-deploy` e `Organika/sdxl-detector`, só para registro. O Sem-Rastro não é otimizado contra eles.

### Resultados

| Medida | Antes | Depois (modo completo) |
|---|---:|---:|
| Manifesto C2PA | 9 de 10 (5 assinados pela OpenAI, 4 pelo Google) | 0 de 10 |
| EXIF e outros metadados | 4 de 10 | 0 de 10 |
| TrustMark ou DWT lidos na saída | | 0 de 10 |
| SSIM | | 0,880 a 0,990 |
| LPIPS | | 0,004 a 0,089 |
| Tempo por imagem | | 2 a 6 s |

A imagem sem C2PA na entrada provavelmente perdeu o manifesto antes de chegar à equipe. No modo rápido (só metadados), o SSIM é 1,000 e o tempo fica entre 0,2 e 0,7 s.

Os classificadores de estilo continuam marcando as imagens como IA depois da limpeza (haywoodsloan: de 0,50–1,00 para 0,89–1,00). Na imagem que já chegou sem C2PA, a pontuação subiu de 0,00 para 0,89, porque a regeneração por difusão deixa padrões que esses classificadores reconhecem. O SynthID não tem leitor público; a verificação dele fica com o verificador do próprio Google.

## Versão 0.4.0: dessincronização geométrica

### Motivo

A prova da 0.3.12 usava as mesmas quatro famílias de marca da calibração. Para medir uma marca desconhecida, a 0.4.0 acrescentou duas famílias à prova sem mudar o modo cego: DWT-DCT (`invisible-watermark`, método `dwtDct`) e uma marca própria de espalhamento espectral na DCT da luminância (`bateria/espectro.py`, 32 bits, leitura cega por correlação com branqueamento).

Com o modo cego da 0.3.12, a marca espectral sobreviveu em **20 de 20** imagens, com 94% a 100% dos bits corretos. A regeneração direta com força de 0,12 a 0,40 também não bastou: removeu 7 a 9 de 10, com SSIM entre 0,58 e 0,66. Uma rotação de 0,6° com zoom de 2% removeu 20 de 20 (no máximo 53% dos bits, nível de acaso).

### Mudança

O plugin `dessincronizar` gira a imagem entre 0,5° e 0,8°, amplia entre 2% e 3% (desde a 0.6.0, mais em imagens alongadas, e com ângulo menor acima de cerca de 14:1) e desloca até 1,5 pixel, num único reamostramento bicúbico, recortando de volta ao tamanho original. Os valores vêm de uma semente derivada dos pixels da entrada. A mesma entrada gera a mesma saída, e o relatório não grava os valores, para que não seja possível desfazer a transformação a partir da saída. O modo completo passou a ser `dessincronizar`, `cego`, `metadados`. O modo cego em si não mudou (0.3.12).

SSIM e LPIPS do relatório comparam a saída com a referência já transformada, ou seja, medem a perda de conteúdo. A coluna "LPIPS contra a fonte" compara com o original sem alinhamento e inclui o efeito da geometria.

### Resultado

As 20 fontes novas são 10 imagens de IA e 10 fotos reais do dataset `julienlucas/midjourney-dalle-sd-nanobananapro-dataset` (itens 30 a 39 de cada classe), conferidas contra o conjunto de desenvolvimento. Execução `prova-20261222T042907Z-e53cb471`, GPU RTX 5070.

| Marca | Válidas | Marca removida | Critério completo | Alarme falso do leitor | SSIM mínimo | LPIPS máximo | LPIPS contra a fonte (média) |
|---|---:|---:|---:|---:|---:|---:|---:|
| DWT nova | 20 | 20 | 19 | 1 | 0,855 | 0,089 | 0,136 |
| RivaGAN | 20 | 20 | 19 | 1 | 0,852 | 0,098 | 0,143 |
| Stable Signature | 20 | 20 | 20 | 0 | 0,861 | 0,080 | 0,161 |
| TrustMark Q | 20 | 20 | 20 | 0 | 0,857 | 0,097 | 0,129 |
| DWT-DCT | 6 | 6 | 6 | 0 | 0,855 | 0,081 | 0,138 |
| Espalhamento espectral | 20 | 20 | 18 | 2 | 0,857 | 0,095 | 0,159 |

A marca inserida saiu em 106 de 106 entradas válidas. As quatro reprovações vêm do leitor TrustMark do próprio pipeline, que acusou sinal só na saída, sem sinal na fonte nem na entrada. A prova conta esses casos em `falhas_so_por_alarme_falso`. DWT-DCT tem só 6 entradas válidas porque o próprio método lê mal a marca intacta em muitas imagens.

### Detectores de estilo

Classificadores abertos de imagem de IA nas mesmas 20 fontes (10 de IA, 10 fotos), contando probabilidade de IA acima de 0,5:

| Detector | IA antes | IA depois | Fotos antes | Fotos depois |
|---|---:|---:|---:|---:|
| `haywoodsloan/ai-image-detector-deploy` | 8/10 | 10/10 | 0/10 | 4/10 |
| `Organika/sdxl-detector` | 8/10 | 7/10 | 1/10 | 3/10 |
| `umm-maybe/AI-image-detector` | 3/10 | 2/10 | 2/10 | 2/10 |

A regeneração usa um modelo de difusão, então a saída pode parecer mais "gerada" que a entrada. Ruído de sensor (sigma 2 a 4) e JPEG (75 a 90) depois do modo completo variaram no máximo uma ou duas imagens.

### Limites

- Detectores de estilo continuam reconhecendo imagens de IA, e passam a marcar parte das fotos processadas.
- A marca espectral motivou a mudança. Depois disso ela deixou de ser desconhecida: só DWT-DCT continua fora de qualquer decisão de projeto. Uma prova futura precisa de outra família nova (por exemplo, Tree-Ring).
- Marcas com sincronização geométrica própria (padrões de referência, leitura invariante a rotação) não foram testadas. SynthID e a marca da OpenAI continuam sem leitor público.
- A geometria corta de 2% a 3% das bordas e gira o conteúdo de leve. Para uso em que o enquadramento exato importa, use `--etapas cego` (sem geometria).

## Modo cego da versão 0.3.12

A versão resolveu as **26 pendências da 0.3.11** nos dois dispositivos. Na prova independente, passou em **73/78 (93,59%)** das entradas válidas nas duas plataformas. A 0.3.11 havia passado em 70/78 com os mesmos arquivos. Nenhuma entrada aprovada na versão anterior perdeu a aprovação no mesmo dispositivo.

### Como o ajuste foi escolhido

A calibração usou os resultados de imagens conhecidas, incluindo as reprovações. O processo comparou correções de luminância e cor por faixas de contraste, textura, limite de cor, SSIM e LPIPS. A árvore de decisão tem 31 grupos finais com pelo menos 45 observações e 11 fontes diferentes por grupo. Uma observação corresponde a uma entrada marcada em um dispositivo. A CPU e a GPU usam a mesma regra.

O plugin avalia no máximo uma correção final sobre a proposta já quantizada. Só a aceita se os pixels continuarem diferentes da entrada, o SSIM aumentar, o LPIPS diminuir e as metas continuarem atendidas. O processador não recebe nome de arquivo, identificador da amostra, marca ou leitura dos detectores. Veja os [campos do relatório](operacao.md#ajuste-final-da-versão-0312).

A primeira candidata passou no histórico da GPU. Na prova seguinte, com 20 fontes e 80 entradas, ela passou em 73. Cinco falhas já existiam na 0.3.11. Duas eram regressões em `bsds_43083.jpg` com RivaGAN e em `gerada_008.png` com Stable Signature. A execução dessa candidata na CPU foi interrompida. O lote passou a fazer parte do desenvolvimento. A prova independente abaixo usa outro sorteio.

### Comparação com a 0.3.11

As duas versões processaram as mesmas entradas. As colunas de aprovação exigem sucesso na CPU e na GPU ao mesmo tempo. As colunas de qualidade incluem todas as saídas, até as excluídas da eficácia, e consideram o maior LPIPS entre relatório e conferências.

| Conjunto | Entradas | Excluídas | 0.3.11 | 0.3.12 | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|
| 26 pendências | 26 | 0 | 0/26 | 26/26 | 0,858035 | 0,097152 |
| 18 originais | 18 | 0 | 18/18 | 18/18 | 0,850304 | 0,089505 |
| Histórico da 0.3.11 | 1330 | 19 | 1285/1311 | 1311/1311 | 0,850051 | 0,099725 |
| Primeira prova incorporada | 80 | 0 | 73/80 | 80/80 | 0,854108 | 0,092330 |
| Desenvolvimento completo | 1410 | 19 | 1358/1391 | 1391/1391 | 0,850051 | 0,099725 |
| Prova independente | 80 | 2 | 70/78 | 73/78 | 0,851108 | 0,097208 |

Os dois primeiros grupos já fazem parte do histórico. A versão 0.3.12 processou 1.410 entradas de desenvolvimento e 80 independentes em cada dispositivo. As 2.980 saídas atingiram SSIM maior que 0,85 e LPIPS menor que 0,10. O menor SSIM foi 0,850051 e o maior LPIPS foi 0,099725. A margem estreita exige comparar os valores sem arredondamento.

No desenvolvimento, a etapa aceitou 605 ajustes na CPU e 605 na GPU. Cada ajuste melhorou as duas métricas em relação à proposta imediatamente anterior. A ordem de execução na CPU também pode afetar os pixels. Em quatro saídas sem ajuste final, uma das métricas piorou menos de 0,000005 em relação ao arquivo histórico. A 0.3.11 reproduziu os mesmos quatro PNGs da 0.3.12 ao processar essas entradas com o modelo já aquecido.

### Verificação dos 26 casos

Na versão anterior, 23 reprovações ocorreram no processamento pela CPU e três pela GPU. O TrustMark Q sinalizou 23 saídas, inclusive casos com outras marcas inseridas. O RivaGAN detectou duas mensagens diretas e uma invertida. A nova execução gerou 52 PNGs para esse grupo. As 624 releituras do TrustMark Q foram negativas.

<details>
<summary>Ver dispositivo da falha anterior e qualidade da saída corrigida</summary>

| Arquivo | Fonte | Marca inserida | Dispositivo | Sinal na 0.3.11 | SSIM | LPIPS máximo |
|---|---|---|---|---|---:|---:|
| `bsds_296007.jpg` | `d271c849ec0a` | Stable Signature | CPU | TrustMark Q | 0,927663 | 0,056657 |
| `bsds_42049.jpg` | `a947a1fc0f0f` | Stable Signature | CPU | TrustMark Q | 0,954976 | 0,019768 |
| `bsds_33039.jpg` | `9a54f363c4ab` | RivaGAN | CPU | TrustMark Q | 0,942982 | 0,072879 |
| `bsds_42049.jpg` | `a947a1fc0f0f` | RivaGAN | CPU | TrustMark Q | 0,910242 | 0,040899 |
| `gerada_020.png` | `581ba0c2b85f` | RivaGAN | CPU | RivaGAN | 0,869467 | 0,075158 |
| `1_032.png` | `0d3f1cacbe75` | TrustMark Q | CPU | TrustMark Q | 0,924512 | 0,085786 |
| `1_029.png` | `0964b739f486` | RivaGAN | CPU | TrustMark Q | 0,903000 | 0,080878 |
| `1_033.png` | `a39aeffb74fa` | Stable Signature | CPU | TrustMark Q | 0,903965 | 0,065154 |
| `1_036.png` | `781d434d7907` | Stable Signature | CPU | TrustMark Q | 0,893518 | 0,042341 |
| `1_037.png` | `4493bedecf3b` | Stable Signature | CPU | TrustMark Q | 0,895293 | 0,051377 |
| `0_037.png` | `9e09f5368a79` | RivaGAN | CPU | TrustMark Q | 0,868516 | 0,080957 |
| `gerada_002.png` | `6829323fbe8a` | Stable Signature | CPU | TrustMark Q | 0,860197 | 0,080064 |
| `gerada_003.png` | `79c014638337` | DWT | CPU | TrustMark Q | 0,868685 | 0,055397 |
| `bsds_253055.jpg` | `9e7248e46832` | DWT | CPU | TrustMark Q | 0,875912 | 0,058807 |
| `bsds_296059.jpg` | `9601b534d812` | Stable Signature | CPU | TrustMark Q | 0,921659 | 0,046162 |
| `gerada_007.png` | `8a83e288a177` | DWT | CPU | TrustMark Q | 0,870884 | 0,045869 |
| `bsds_220075.jpg` | `0fcc3e2e5b34` | TrustMark Q | CPU | TrustMark Q | 0,928466 | 0,047707 |
| `bsds_86000.jpg` | `216fca8c3f04` | Stable Signature | CPU | TrustMark Q | 0,933207 | 0,026223 |
| `gerada_005.png` | `575547c9152a` | RivaGAN | CPU | RivaGAN | 0,869365 | 0,070894 |
| `bsds_159008.jpg` | `ce52eb682bc3` | Stable Signature | CPU | TrustMark Q | 0,928990 | 0,034260 |
| `bsds_54082.jpg` | `b5a25d284128` | RivaGAN | CPU | RivaGAN invertida | 0,860273 | 0,097152 |
| `gerada_001.png` | `82bd24b1d9ae` | RivaGAN | CPU | TrustMark Q | 0,860137 | 0,041161 |
| `gerada_005.png` | `211dd4f0d2aa` | RivaGAN | CPU | TrustMark Q | 0,880466 | 0,066308 |
| `bsds_54005.jpg` | `dd779e6b4a42` | Stable Signature | GPU | TrustMark Q | 0,910800 | 0,072147 |
| `gerada_001.png` | `8ffaed84d5dd` | Stable Signature | GPU | TrustMark Q | 0,901086 | 0,032775 |
| `gerada_009.png` | `ceec0d901f06` | Stable Signature | GPU | TrustMark Q | 0,865643 | 0,034679 |

Os primeiros 12 caracteres do SHA-256 da fonte distinguem imagens de mesmo nome.

</details>

### Prova independente com 20 novas fontes

Depois de fixar o código, o ensaio sorteou dez fotos do conjunto de treino do BSDS300 e gerou dez imagens com SD-Turbo. A conferência dos pixels RGB a 512 × 512 verificou a separação de 400 fontes anteriores e de outras 100 imagens locais. Cada fonte recebeu as quatro marcas separadamente. Os critérios de entrada excluíram `bsds_55067.jpg` com Stable Signature, cuja marca inicial atingiu 40/48 bits, e `gerada_005.png` com TrustMark Q, cujo controle já tinha sinal.

| Marca | Entradas | Excluídas | 0.3.11 | 0.3.12 | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|
| DWT | 20 | 0 | 20/20 | 20/20 | 0,854393 | 0,091786 |
| TrustMark Q | 20 | 1 | 19/19 | 19/19 | 0,882971 | 0,086168 |
| Stable Signature | 20 | 1 | 15/19 | 17/19 | 0,854407 | 0,064797 |
| RivaGAN | 20 | 0 | 16/20 | 17/20 | 0,851108 | 0,097208 |

A CPU aprovou 74/78 e a GPU aprovou 77/78. Uma execução de conferência com um processo de CPU e a repetição com dois processos concordaram nos 80 vereditos. As duas execuções geraram 79 PNGs idênticos. Em `bsds_106020.jpg` com TrustMark Q, 75 dos 262.144 pixels diferiram em até um nível por canal. Em cada caso, a releitura de TrustMark Q usou três passagens na GPU e três em cada configuração de uma, duas e quatro threads na CPU.

| Arquivo | Marca inserida | Processamento | Sinal na saída | SSIM | LPIPS máximo |
|---|---|---|---|---:|---:|
| `bsds_67079.jpg` | Stable Signature | CPU | TrustMark Q em 12/12 releituras | 0,936149 | 0,047112 |
| `gerada_009.png` | Stable Signature | CPU | TrustMark Q em 12/12 releituras | 0,877920 | 0,031984 |
| `bsds_103041.jpg` | RivaGAN | CPU | TrustMark Q em 3/12 releituras | 0,876357 | 0,085152 |
| `gerada_000.png` | RivaGAN | CPU | 28/32 bits | 0,857609 | 0,084269 |
| `gerada_008.png` | RivaGAN | GPU | TrustMark Q em 12/12 releituras | 0,867913 | 0,066289 |

As cinco saídas reprovadas são idênticas em bytes às da versão anterior. Nos quatro casos de TrustMark Q, as leituras da fonte e da entrada foram negativas. O sinal apareceu somente na saída. Em `gerada_000.png` com RivaGAN, a leitura de 28/32 bits superou o limiar de 85%. Os nomes podem se repetir entre sorteios. A prova independente permaneceu fora da calibração.

A execução usou um Intel Core Ultra 9 285K e uma GeForce RTX 5070. A CLI e a API geraram os mesmos PNGs que o pipeline em 100 entradas renomeadas na GPU. A verificação de metadados preservou os pixels de 76 arquivos em sete formatos. Para repetir o ensaio com outras fontes, consulte [como executar a prova pareada](#como-repetir-uma-prova-pareada).

## Modo cego da versão 0.3.11

O Sem-Rastro usa a textura, o contraste e as métricas da própria imagem para ajustar a intensidade da transformação. O refinamento só substitui a primeira proposta aprovada se aumentar o SSIM e reduzir o LPIPS. Os leitores recebem o PNG final e não provocam novas tentativas. Veja os [parâmetros de operação](operacao.md#limites-do-modo-completo).

### Quatro casos que falharam em 0.3.10

Cada entrada marcada foi processada uma vez na CPU e uma na GPU. A última coluna conta os sinais de TrustMark Q em três releituras na GPU e nove na CPU, com uma, duas e quatro threads. A entrada `bsds_20008.jpg` recebeu duas marcas em ensaios separados.

| Fonte | Marca inserida | Processamento | Resultado em 0.3.10 | SSIM | LPIPS | Q positivo |
|---|---|---|---|---:|---:|---:|
| `bsds_20008.jpg` | TrustMark Q | CPU | Aprovada | 0,918590 | 0,061362 | 0/12 |
| `bsds_20008.jpg` | TrustMark Q | GPU | Reprovada | 0,917636 | 0,061391 | 0/12 |
| `bsds_68077.jpg` | RivaGAN | CPU | Reprovada | 0,858404 | 0,071129 | 0/12 |
| `bsds_68077.jpg` | RivaGAN | GPU | Aprovada | 0,857480 | 0,073215 | 0/12 |
| `gerada_002.png` | RivaGAN | CPU | Reprovada | 0,863039 | 0,053478 | 0/12 |
| `gerada_002.png` | RivaGAN | GPU | Aprovada | 0,863149 | 0,056140 | 0/12 |
| `bsds_20008.jpg` | DWT | CPU | Reprovada | 0,880044 | 0,069152 | 0/12 |
| `bsds_20008.jpg` | DWT | GPU | Aprovada | 0,878756 | 0,069077 | 0/12 |

Os oito PNGs passaram nos limites de qualidade e nas 96 releituras. Com RivaGAN, a leitura de `bsds_68077.jpg` recuperou 18 de 32 bits na CPU e 15 na GPU. Em `gerada_002.png`, foram 21 e 22 bits. O critério rejeita 28 ou mais acertos e também quatro ou menos.

### Histórico e seleção de desenvolvimento

O histórico inclui a prova da versão anterior, já usada para ajustar o método. A comparação direta na CPU tem 152 entradas. A ampliação acrescentou as outras 1.098. A GPU e a CPU processaram o histórico inteiro. Os subgrupos se sobrepõem. A eficácia usa entradas válidas e as colunas de qualidade incluem todas as saídas, com o maior LPIPS entre as leituras nos dois dispositivos.

| Grupo | Processadas | Excluídas | Aprovadas em 0.3.10 | Aprovadas em 0.3.11 | Eficácia | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|---:|
| 18 originais na CPU | 18 | 0 | 18/18 | 18/18 | 100,00% | 0,851267 | 0,089505 |
| 18 originais na GPU | 18 | 0 | 18/18 | 18/18 | 100,00% | 0,850304 | 0,088992 |
| Prova anterior na CPU | 80 | 0 | 77/80 | 80/80 | 100,00% | 0,853196 | 0,097811 |
| Prova anterior na GPU | 80 | 0 | 79/80 | 80/80 | 100,00% | 0,850051 | 0,096684 |
| Seleção anterior na CPU | 152 | 0 | 149/152 | 152/152 | 100,00% | 0,851267 | 0,097811 |
| Ampliação na CPU | 1098 | 19 | — | 1056/1079 | 97,87% | 0,850560 | 0,099363 |
| Histórico na CPU | 1250 | 19 | — | 1208/1231 | 98,13% | 0,850560 | 0,099363 |
| Histórico na GPU | 1250 | 19 | 1230/1231 | 1231/1231 | 100,00% | 0,850051 | 0,099921 |

No histórico, **1208/1231** passaram nos dois dispositivos. A comparação com 0.3.10 não encontrou regressões nos 1.250 casos da GPU nem nas 152 entradas anteriores da CPU. Na GPU, 113 PNGs mudaram e 111 deles melhoraram as duas métricas. A CLI e a API produziram os mesmos bytes do pipeline em 76 entradas renomeadas. Outro ensaio, com 76 arquivos em sete formatos, validou a preservação de pixels no modo de metadados.

### Reprovações do histórico na CPU

A ampliação identificou 23 saídas reprovadas. O TrustMark Q sinalizou 20 delas. Em 18 casos, as 12 releituras do controle e as 12 da entrada foram negativas para Q. O sinal apareceu somente na saída. Nas outras duas entradas, a prova inseriu a própria marca Q. Em uma dessas saídas, `bsds_220075.jpg`, a mensagem lida coincidiu com a inserida. O RivaGAN sinalizou outras três, incluindo uma correspondência invertida. As leituras das famílias de teste ocorreram sobre o PNG gravado.

Em 17 das 23 saídas, o próprio relatório da CPU indicou `sinal_detectado`. As seis restantes tinham o estado `processado_sem_confirmacao`. Três acionaram o leitor Q somente na GPU e três falharam na prova de RivaGAN, que exige a mensagem de teste. Esse é o motivo para manter a conferência independente.

Os 12 primeiros caracteres do SHA-256 da fonte distinguem imagens com o mesmo nome. Os grupos de 18 e 152 entradas já estão incluídos no histórico.

<details>
<summary>Consultar as 23 entradas e leituras da CPU</summary>

| Arquivo | Fonte | Marca inserida | Motivo | SSIM | LPIPS |
|---|---|---|---|---:|---:|
| `bsds_296007.jpg` | `d271c849ec0a` | Stable Signature | Q na GPU | 0,919013 | 0,060089 |
| `bsds_42049.jpg` | `a947a1fc0f0f` | Stable Signature | Q na CPU | 0,954701 | 0,020174 |
| `bsds_33039.jpg` | `9a54f363c4ab` | RivaGAN | Q na CPU, Q na GPU | 0,941924 | 0,074518 |
| `bsds_42049.jpg` | `a947a1fc0f0f` | RivaGAN | Q na CPU, Q na GPU | 0,907460 | 0,041993 |
| `gerada_020.png` | `581ba0c2b85f` | RivaGAN | RivaGAN (31/32) | 0,867143 | 0,082911 |
| `1_032.png` | `0d3f1cacbe75` | TrustMark Q | Q na GPU | 0,923419 | 0,086985 |
| `1_029.png` | `0964b739f486` | RivaGAN | Q na CPU | 0,901179 | 0,082769 |
| `1_033.png` | `a39aeffb74fa` | Stable Signature | Q na CPU, Q na GPU | 0,894698 | 0,069154 |
| `1_036.png` | `781d434d7907` | Stable Signature | Q na CPU, Q na GPU | 0,892447 | 0,042741 |
| `1_037.png` | `4493bedecf3b` | Stable Signature | Q na CPU, Q na GPU | 0,892995 | 0,052003 |
| `0_037.png` | `9e09f5368a79` | RivaGAN | Q na CPU | 0,868317 | 0,080996 |
| `gerada_002.png` | `6829323fbe8a` | Stable Signature | Q na CPU | 0,857888 | 0,081422 |
| `gerada_003.png` | `79c014638337` | DWT | Q na GPU | 0,863240 | 0,057290 |
| `bsds_253055.jpg` | `9e7248e46832` | DWT | Q na CPU, Q na GPU | 0,875480 | 0,058877 |
| `bsds_296059.jpg` | `9601b534d812` | Stable Signature | Q na CPU | 0,921507 | 0,046247 |
| `gerada_007.png` | `8a83e288a177` | DWT | Q na CPU | 0,870495 | 0,046138 |
| `bsds_220075.jpg` | `0fcc3e2e5b34` | TrustMark Q | Q na CPU, Q na GPU | 0,926871 | 0,048471 |
| `bsds_86000.jpg` | `216fca8c3f04` | Stable Signature | Q na CPU | 0,933060 | 0,026293 |
| `gerada_005.png` | `575547c9152a` | RivaGAN | RivaGAN (28/32) | 0,854663 | 0,076265 |
| `bsds_159008.jpg` | `ce52eb682bc3` | Stable Signature | Q na CPU, Q na GPU | 0,928609 | 0,034476 |
| `bsds_54082.jpg` | `b5a25d284128` | RivaGAN | inversão (4/32) | 0,859927 | 0,097283 |
| `gerada_001.png` | `82bd24b1d9ae` | RivaGAN | Q na CPU, Q na GPU | 0,859490 | 0,041406 |
| `gerada_005.png` | `211dd4f0d2aa` | RivaGAN | Q na CPU, Q na GPU | 0,865517 | 0,069906 |

</details>

### Prova inédita

Após fixar o processador, o script de amostragem sorteou dez fotos de BSDS300 da partição `train` e gerou dez imagens com SD-Turbo. A conferência dos arquivos e dos pixels RGB em 512 × 512 verificou a separação das 360 fontes anteriores. As novas imagens também diferem de 100 controles adicionais em pixels. Cada fonte recebeu uma marca por vez. A CPU e a GPU processaram o mesmo PNG marcado, que serve de referência para a qualidade.

O SSIM deve ser maior que 0,85 e o LPIPS-Alex v0.1 menor que 0,10, antes do arredondamento. A entrada exige sinal inicial confirmado e controle negativo para a marca do ensaio. No TrustMark Q, a mensagem inicial deve coincidir com a esperada. A saída precisa mudar os pixels, passar na validação do PNG e ter leituras negativas na família de teste, no DWT operacional e no TrustMark Q. Para mensagens em bits, a prova rejeita pelo menos 85% de acertos ou de erros. Qualquer sinal de Q reprova a saída, mesmo com uma mensagem diferente.

| Marca | CPU | GPU | Aprovação nas duas | Eficácia conjunta |
|---|---:|---:|---:|---:|
| TrustMark Q | 20/20 | 20/20 | 20/20 | 100,00% |
| RivaGAN | 20/20 | 20/20 | 20/20 | 100,00% |
| Stable Signature | 20/20 | 17/20 | 17/20 | 85,00% |
| DWT | 20/20 | 20/20 | 20/20 | 100,00% |

A taxa conjunta foi **77/80 (96,25%)**. A CPU teve SSIM mínimo de 0,853529 e LPIPS máximo de 0,099382. Na GPU, os extremos foram 0,853505 e 0,099637. Em 75 das 80 entradas inéditas, as versões 0.3.10 e 0.3.11 geraram PNGs idênticos na GPU. Ambas aprovaram 77 entradas nesse dispositivo.

| Fonte | Marca inserida | Processamento | Motivo da reprovação | SSIM | LPIPS | Q positivo |
|---|---|---|---|---:|---:|---:|
| `bsds_54005.jpg` | Stable Signature | GPU | Q na CPU | 0,909505 | 0,072979 | 9/12 |
| `gerada_001.png` | Stable Signature | GPU | Q na CPU, Q na GPU | 0,900784 | 0,032830 | 12/12 |
| `gerada_009.png` | Stable Signature | GPU | Q na CPU | 0,864527 | 0,034876 | 9/12 |

Nas três saídas da GPU sinalizadas acima, a leitura da assinatura inserida ficou abaixo do limiar. O sinal de Q surgiu apenas na saída. Os controles sem inserção e os arquivos marcados desses três pares deram zero sinais de Q em 12 releituras cada. Em um levantamento separado, pelo menos um dos leitores de Q sinalizou 12 das 380 fontes antes da inserção das marcas de teste. Esses resultados não permitem atribuir um sinal genérico à mensagem inserida. Todas as reprovações permanecem no cálculo.

### Experimento posterior à prova

Depois de registrar a prova, um ensaio exploratório reduziu em um nível os canais com diferenças absolutas superiores a 16, 20 ou 24 níveis em relação à entrada. A alternativa só seria aceita com melhora das duas métricas. A opção de 16 níveis resolveu as três pendências da GPU, mas introduziu outra no mesmo lote e quatro no histórico. As três alternativas causaram regressões. O ensaio foi interrompido após 160 entradas e nenhuma dessas alterações entrou no processador. Para futuras versões, considere essas 20 fontes como desenvolvimento.

Outro ensaio processou as mesmas 80 entradas na GPU e uma seleção anterior de 134 entradas de 512 × 512. O teste variou a precisão da difusão e o dispositivo usado para gerar os números aleatórios. Todas as alternativas falharam em entradas anteriores já aprovadas. A versão 0.3.11 mantém o cálculo em 16 bits e o gerador da GPU para CUDA, com 32 bits e gerador local para a CPU.

| Precisão na GPU | Gerador | Prova de 80 entradas | Seleção de 134 anteriores |
|---|---|---:|---:|
| 16 bits | GPU | 77/80 | 134/134 |
| 32 bits | GPU | 78/80 | 131/134 |
| 16 bits | CPU | 76/80 | 131/134 |
| 32 bits | CPU | 80/80 | 132/134 |

### Como repetir uma prova pareada

Execute na raiz do repositório com CUDA, os extras de bateria e os pesos de Stable Signature instalados. Use diretórios separados de fontes inéditas e de desenvolvimento. O primeiro comando imprime a pasta criada. Substitua `prova-IDENTIFICADOR` pelo nome impresso antes de executar o segundo comando.

```bash
.venv/bin/python -m bateria.prova dados/ineditas --desenvolvimento dados/ajuste --saida dados/execucoes
.venv/bin/python -m bateria.pareada dados/execucoes/prova-IDENTIFICADOR dados/ineditas --saida dados/execucoes --processos 2 --threads 8
```

A segunda etapa exige os mesmos arquivos e a mesma versão dos módulos da prova. Cada processo de CPU carrega o próprio modelo. Por padrão, há um processo com quatro threads. O relatório `pares.json` inclui as métricas e as releituras de cada dispositivo. O arquivo `resumo.json` mostra o resultado por família. Cada execução cria uma pasta exclusiva.

As duas baterias retornam 0 quando todas as entradas válidas passam e 3 quando alguma falha. A prova inicial com código 3 continua apta à comparação pareada. O código 1 indica erro ou família sem entradas válidas. As 19 exclusões ocorreram no histórico. As exclusões ficam fora do denominador de eficácia e permanecem no relatório de qualidade.

## Modo cego da versão 0.3.10

O programa escolhe a composição usando apenas a imagem, o SSIM e o LPIPS. A versão 0.3.10 preserva mais luminosidade na transição entre os ganhos de detalhe e tenta uma correção de cor mais local antes dos perfis de menor intensidade. Os detectores avaliam o arquivo depois da transformação. Consulte os [parâmetros de composição](operacao.md#limites-do-modo-completo).

### Os três casos pendentes de 0.3.9

Cada linha representa uma execução completa a partir do PNG marcado. A última coluna soma três releituras de TrustMark Q na GPU e nove na CPU, com uma, duas e quatro threads. A coluna de bits compara a leitura da mensagem inserida com o valor esperado.

| Arquivo | Marca inserida | Processamento | SSIM | LPIPS | Bits corretos | Sinais de Q |
|---|---|---|---:|---:|---:|---:|
| `bsds_102061.jpg` | RivaGAN | CPU | 0,867339 | 0,084102 | 18/32 | 0/12 |
| `bsds_102061.jpg` | RivaGAN | GPU | 0,866892 | 0,083946 | 18/32 | 0/12 |
| `gerada_002.png` | RivaGAN | CPU | 0,886494 | 0,096158 | 18/32 | 0/12 |
| `gerada_002.png` | RivaGAN | GPU | 0,885591 | 0,097282 | 19/32 | 0/12 |
| `gerada_009.png` | DWT | CPU | 0,895623 | 0,021092 | 58/96 | 0/12 |
| `gerada_009.png` | DWT | GPU | 0,895938 | 0,020454 | 53/96 | 0/12 |

Em `gerada_002.png`, o RivaGAN recuperava os 32 bits nos dois dispositivos. A nova composição com `sigma_cor` de 2,5 reduziu os acertos para 18 e 19 bits. Para mensagens de 32 bits, a prova rejeita 28 ou mais acertos e também quatro ou menos, para cobrir a inversão.

Em `bsds_102061.jpg` e `gerada_009.png`, o TrustMark Q sinalizava cada saída da GPU em 12 de 12 leituras. No primeiro caso o sinal só apareceu na saída anterior. No segundo, a fonte sem a marca de teste já acionava o leitor de Q. A entrada com DWT permaneceu válida porque o controle de DWT era negativo. A marca inserida em cada par e os demais sinais da saída são avaliados separadamente.

### Regressão com entradas conhecidas

O histórico inclui a prova anterior, usada agora para desenvolvimento. A GPU processou as 1.170 entradas. A CPU processou 54 casos críticos e as 18 imagens originais. A verificação de TrustMark Q e a medição de LPIPS foram repetidas nos dois dispositivos para cada saída. A CLI e a API local produziram os mesmos bytes do pipeline na GPU nos 54 casos críticos, inclusive após renomear as entradas.

Na GPU, a versão 0.3.10 alterou 58 dos 1.170 PNGs da regressão. Em 57 deles, o refinamento da luminosidade elevou o SSIM e reduziu o LPIPS em relação à versão anterior. Em `gerada_002.png` com RivaGAN, a mudança de cor reduziu a correspondência dos bits com uma perda de fidelidade dentro dos limites. As 1.148 entradas que já passavam continuaram aprovadas.

Os subgrupos se sobrepõem. A coluna de eficácia considera somente entradas com sinal inicial confirmado e controle negativo quando aplicável. O traço indica que o grupo completo não foi comparado com a versão anterior nesse dispositivo. As colunas de qualidade mostram os extremos entre todas as saídas, incluindo as excluídas e as releituras de LPIPS.

| Conjunto | Processadas | Excluídas | Aprovadas em 0.3.9 | Aprovadas em 0.3.10 | Eficácia | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|---:|
| Histórico anterior à prova de 0.3.9 na GPU | 1090 | 18 | 1072/1072 | 1072/1072 | 100,00% | 0,850249 | 0,099921 |
| Prova de 0.3.9 na GPU | 80 | 1 | 76/79 | 79/79 | 100,00% | 0,854329 | 0,097282 |
| 18 originais na GPU | 18 | 0 | 18/18 | 18/18 | 100,00% | 0,850304 | 0,088992 |
| 18 originais na CPU | 18 | 0 | — | 18/18 | 100,00% | 0,851267 | 0,089505 |
| Regressão na CPU | 72 | 0 | — | 72/72 | 100,00% | 0,851267 | 0,096438 |
| Regressão na GPU | 1170 | 19 | 1148/1151 | 1151/1151 | 100,00% | 0,850249 | 0,099921 |

### Prova com imagens inéditas

Após fixar o código, foram sorteadas dez fotos de BSDS300 da partição `train` e geradas dez imagens com SD-Turbo. A comparação dos arquivos e dos pixels RGB em 512 × 512 confirmou que nenhuma dessas imagens repetia as 340 fontes anteriores. Cada fonte recebeu uma marca por vez. CPU e GPU processaram os mesmos 80 arquivos. A referência para SSIM e LPIPS-Alex v0.1 foi a entrada marcada. Os limites estritos foram SSIM > 0,85 e LPIPS < 0,10 sem arredondamento. A coluna conjunta exige aprovação das duas execuções para a mesma entrada.

| Família | GPU em 0.3.9 | GPU em 0.3.10 | CPU em 0.3.10 | Ambas em 0.3.10 |
|---|---:|---:|---:|---:|
| TrustMark Q | 19/20 | 19/20 | 20/20 | 19/20 |
| RivaGAN | 20/20 | 20/20 | 18/20 | 18/20 |
| Stable Signature | 20/20 | 20/20 | 20/20 | 20/20 |
| DWT | 20/20 | 20/20 | 19/20 | 19/20 |
| Total | 79/80 | 79/80 | 77/80 | 76/80 |

A eficácia conjunta foi de 95,00%. A comparação por SHA-256 confirmou que 0.3.9 e 0.3.10 geraram os mesmos PNGs nas 80 entradas inéditas da GPU. A melhora na regressão não se repetiu nesta amostra. Na CPU, o SSIM mínimo foi 0,853196 e o LPIPS máximo foi 0,097811. Na GPU, os valores foram 0,850051 e 0,096684, respectivamente.

Em `bsds_20008.jpg` com TrustMark Q, o leitor confirmou a mensagem esperada na entrada. O PNG gerado na GPU acionou o leitor nas 12 releituras, com uma mensagem diferente da original. O controle e o PNG da CPU tiveram zero leituras positivas em 12 cada. O protocolo rejeita qualquer presença de Q na saída.

- Em `bsds_68077.jpg` com RivaGAN, os dois leitores detectaram TrustMark Q na saída da CPU. O SSIM foi 0,855118 e o LPIPS foi 0,071863.
- Em `gerada_002.png` com RivaGAN, o leitor da GPU detectou TrustMark Q na saída da CPU. O SSIM foi 0,861120 e o LPIPS foi 0,053648.
- Em `bsds_20008.jpg` com DWT, os dois leitores detectaram TrustMark Q na saída da CPU. O SSIM foi 0,877329 e o LPIPS foi 0,069869.

A reexecução de 0.3.9 na CPU foi restrita aos quatro pares com falha em pelo menos um dispositivo. Os vereditos da CPU foram os mesmos nas duas versões. Os três PNGs reprovados na CPU foram idênticos nas duas versões. Na saída aprovada da CPU para a entrada com TrustMark Q em `bsds_20008.jpg`, houve uma diferença de um nível em 57 pixels.

A imagem inédita `gerada_002.png` tem o mesmo nome de uma das três entradas anteriores. As fontes e os arquivos marcados são diferentes. Na prova nova com RivaGAN, o PNG da CPU teve 21 acertos de 32 bits e as três leituras de TrustMark Q na GPU deram positivo. As nove leituras na CPU deram negativo. A discordância reprova o par pelo critério conjunto.

Os resultados descrevem as combinações testadas. As quatro variantes de uma fonte compartilham a mesma cena. Uma leitura negativa não demonstra a ausência de qualquer outra marca.

## Modo cego da versão 0.3.9

A versão 0.3.9 resolveu as três pendências da prova anterior. Nas 992 entradas válidas dos lotes de 0.3.8 e anteriores, a regressão na GPU passou de 989 para 992 aprovações. O teste adicional encontrou duas falhas durante o desenvolvimento. Após o ajuste, esse lote passou por completo e entrou na regressão. O teste de generalização usou 20 fontes inéditas e ficou fora da calibração.

### Três casos de regressão

A coluna de processamento indica onde rodaram a difusão e a avaliação perceptual. O SSIM e o LPIPS comparam a saída com a entrada marcada. A penúltima coluna mostra os acertos do leitor da mensagem inserida. A última coluna conta releituras positivas de TrustMark Q, com três verificações na RTX 5070 e nove no Core Ultra 9 285K usando uma, duas e quatro threads.

| Arquivo | Marca inserida | Processamento | SSIM | LPIPS | Bits corretos | Sinais de Q |
|---|---|---|---:|---:|---:|---:|
| `gerada_000.png` | Stable Signature | CPU | 0,900061 | 0,044652 | 25/48 | 0/12 |
| `gerada_000.png` | Stable Signature | GPU | 0,899171 | 0,042941 | 24/48 | 0/12 |
| `gerada_008.png` | RivaGAN | CPU | 0,867857 | 0,087236 | 7/32 | 0/12 |
| `gerada_008.png` | RivaGAN | GPU | 0,866881 | 0,084879 | 6/32 | 0/12 |
| `bsds_19021.jpg` | DWT | CPU | 0,862821 | 0,096432 | 49/96 | 0/12 |
| `bsds_19021.jpg` | DWT | GPU | 0,862646 | 0,095084 | 53/96 | 0/12 |

Na versão 0.3.8, o TrustMark Q sinalizava as saídas da GPU de `gerada_000.png` e `bsds_19021.jpg` nas 12 releituras de cada arquivo. Nas duas imagens, o leitor ficou negativo nos controles e nas entradas marcadas. A prova conjunta rejeita qualquer saída que acione esse leitor, mesmo quando a marca inserida é de outra família.

Em `gerada_008.png`, o RivaGAN acertava 4 de 32 bits na GPU e 28 após a inversão. Com o novo ajuste, acertou 6 bits na GPU e 7 na CPU. As leituras invertidas ficaram em 26 e 25 bits, respectivamente, abaixo do mínimo de 28 para sinalizar. A mesma fonte, de SHA-256 iniciado por `a157bd643aea`, já acionava o TrustMark Q antes da inserção de marcas. Por isso, o ensaio específico de TrustMark Q dessa fonte continua excluído. A entrada com RivaGAN era válida.

### Ajuste e verificação

O perfil mais forte suaviza o início do refinamento e antecipa a parcela adicional conforme a distância perceptual aumenta. Essa mudança só se aplica quando o ganho de cor é unitário. Com reforço de cor em áreas lisas, mantém a transição anterior. O teste na CPU com `gerada_025.png` e DWT revelou que aplicar as duas mudanças juntas podia produzir sinal de Q. Depois da correção, as duas plataformas aprovaram esse caso.

Quando o LPIPS da primeira proposta aprovada passa de 0,080, o programa também tenta recuperar margem perceptual. O refinamento só substitui essa proposta se os pixels mudarem, o SSIM aumentar e o LPIPS diminuir. As [regras de composição](operacao.md#limites-do-modo-completo) usam a aparência da imagem e as medidas de qualidade. A leitura de marcas acontece depois da definição do PNG.

### Lote adicional incorporado à regressão

Antes do ajuste final, a versão em desenvolvimento aprovou 78 de 80 entradas nesse lote. A versão 0.3.8 aprovou 79. Nos dois casos abaixo, apenas o leitor de TrustMark Q na GPU sinalizou o PNG gerado na GPU. A primeira falha apareceu durante o desenvolvimento e a segunda já existia em 0.3.8.

| Arquivo | Prefixo SHA-256 da fonte | Marca | SSIM CPU | LPIPS CPU | SSIM GPU | LPIPS GPU |
|---|---|---|---:|---:|---:|---:|
| `gerada_000.png` | `b51837e32720` | Stable Signature | 0,909114 | 0,034515 | 0,908823 | 0,036397 |
| `gerada_009.png` | `43b65a65b8d5` | RivaGAN | 0,892029 | 0,028551 | 0,889570 | 0,030676 |

A tabela mostra a medição depois do ajuste. Os dois casos passaram nos dois dispositivos. As fontes geradas podem ter o mesmo nome em lotes diferentes. O protocolo distingue as imagens pelo hash. O lote adicional usou a chave de sorteio `b5a5a0ece10dc49b6142beec80c7d1c7`, a semente de geração `401002324` e a semente de marcas `efc532b1540e80bc58ff4da02905a341`.

### Resultados na máquina com GPU (RTX 5070)

A GPU processou todos os grupos da tabela. As conferências repetiram o LPIPS-Alex v0.1 e as leituras de TrustMark Q na CPU e na GPU. As metas exigem SSIM maior que 0,85 e LPIPS menor que 0,10, sem arredondamento. Os extremos incluem as entradas excluídas da eficácia e a maior medida de LPIPS nas conferências.

| Grupo | Processadas | Excluídas | 0.3.8 | 0.3.9 | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|
| Histórico | 370 | 8 | 362/362 | 362/362 | 0,850249 | 0,098952 |
| Bateria ampliada | 400 | 5 | 395/395 | 395/395 | 0,852934 | 0,099921 |
| Prova de 0.3.6 | 80 | 0 | 80/80 | 80/80 | 0,854228 | 0,096380 |
| Prova de 0.3.7 | 80 | 2 | 78/78 | 78/78 | 0,854434 | 0,099156 |
| Prova de 0.3.8 | 80 | 3 | 74/77 | 77/77 | 0,854424 | 0,099728 |
| Lote adicional | 80 | 0 | 79/80 | 80/80 | 0,853918 | 0,097952 |
| Regressão total | 1090 | 18 | 1068/1072 | 1072/1072 | 0,850249 | 0,099921 |
| Prova inédita | 80 | 1 | 76/79 | 76/79 | 0,854329 | 0,095586 |

A conferência comparou os hashes dos arquivos de entrada e das saídas com os registros da bateria anterior. Das 1.090 saídas, 119 mudaram entre versões. As 1.068 entradas já aprovadas mantiveram a aprovação. As 18 imagens pendentes do lote original passaram novamente na GPU.

O processamento integral na CPU cobriu as 11 combinações válidas das três fontes com as quatro famílias, os 30 casos críticos anteriores e as duas falhas do lote adicional. Todas as 43 entradas passaram, com SSIM mínimo de 0,854787 e LPIPS máximo de 0,096438. A CLI e a API reproduziram os 43 PNGs da execução na GPU, byte a byte, mesmo com nomes de entrada diferentes.

### Prova com fontes inéditas

Depois de registrar os hashes do código, o teste usou as dez fotos ainda disponíveis no conjunto de teste do [BSDS300 de Berkeley](https://www2.eecs.berkeley.edu/Research/Projects/CS/vision/bsds/). A seleção ordenou o SHA-256 de `chave/caminho` com a chave `2668461a93990edad3797e22bdaa77dc`. O SD-Turbo gerou outras dez imagens a partir da semente `354676227`. A conferência descartou sobreposição de arquivos e de pixels normalizados em 512 × 512 com as 320 fontes anteriores. As marcas usaram a semente `d8b57b4b8de397235628d0bc700c4a81`.

| Família | 0.3.8 | 0.3.9 |
|---|---:|---:|
| TrustMark Q | 19/19 | 19/19 |
| Stable Signature | 20/20 | 20/20 |
| RivaGAN | 18/20 | 18/20 |
| DWT | 19/20 | 19/20 |

A única exclusão ocorreu porque o TrustMark Q já sinalizava a foto de controle antes da inserção da marca.

- `gerada_009.png` · TrustMark Q · controle positivo

A tabela detalha as falhas de processamento na GPU. Os testes de diagnóstico na CPU aparecem separadamente e preservam a contagem original da prova.

| Arquivo | Marca inserida | Motivo da reprovação | SSIM na GPU | LPIPS na GPU | Repetição na CPU | Passou na GPU em 0.3.8 |
|---|---|---|---:|---:|---|---|
| `bsds_102061.jpg` | RivaGAN | TrustMark Q na CPU e na GPU | 0,864137 | 0,084854 | Passou | Não |
| `gerada_002.png` | RivaGAN | RivaGAN | 0,965476 | 0,094302 | Falhou | Não |
| `gerada_009.png` | DWT | TrustMark Q na CPU e na GPU | 0,885892 | 0,022799 | Passou | Não |

Nos ensaios com `bsds_102061.jpg` e `gerada_009.png`, os leitores das mensagens inseridas ficaram negativos. O TrustMark Q sinalizou os dois PNGs da GPU nas 12 releituras de cada um. No segundo caso, a própria imagem de controle já acionava o TrustMark Q. O ensaio com DWT continuou válido porque o seu controle permaneceu negativo para DWT.

Em `gerada_002.png`, o leitor RivaGAN recuperou 32 dos 32 bits nas saídas da GPU e da CPU. Os oito primeiros perfis ultrapassaram o limite de LPIPS. O perfil de três níveis alterou os pixels e passou nas metas visuais, mas preservou a mensagem. O estado operacional `processado_sem_confirmacao` não certifica a remoção de RivaGAN.

| Limite de cor | LPIPS na GPU | LPIPS na CPU |
|---:|---:|---:|
| 22 | 0,140462 | 0,139362 |
| 18 | 0,138757 | 0,137653 |
| 14 | 0,131967 | 0,130976 |
| 11 | 0,123900 | 0,122585 |
| 9 | 0,115099 | 0,113589 |
| 8 | 0,102747 | 0,100530 |
| 7 | 0,102072 | 0,100076 |
| 5 | 0,112240 | 0,110311 |
| 3 | 0,094302 | 0,093249 |

Os resultados valem para os leitores, mensagens e imagens avaliados. Uma leitura negativa não demonstra a ausência de todas as marcas.

## Modo cego da versão 0.3.8

As quatro pendências da prova de 0.3.7 envolviam três imagens. Em cada caso, o TrustMark Q sinalizava o PNG gerado na GPU. A versão 0.3.8 passou nos quatro casos com processamento integral em ambos os dispositivos.

### Leitura dos quatro casos

A coluna de processamento indica onde a difusão e a avaliação perceptual rodaram. A coluna seguinte identifica quais leitores sinalizaram a saída anterior. SSIM e LPIPS comparam a entrada marcada com a saída de 0.3.8. Cada PNG passou por três releituras na RTX 5070 e nove no Core Ultra 9 285K, com uma, duas e quatro threads.

| Foto | Marca inserida | Processamento | Leitor positivo em 0.3.7 | SSIM | LPIPS | Releituras positivas em 0.3.8 |
|---|---|---|---|---:|---:|---:|
| `gerada_008.png` | TrustMark Q | CPU | Nenhum | 0,934103 | 0,039063 | 0/12 |
| `gerada_008.png` | TrustMark Q | GPU | GPU | 0,934749 | 0,039683 | 0/12 |
| `bsds_167062.jpg` | RivaGAN | CPU | Nenhum | 0,894387 | 0,051249 | 0/12 |
| `bsds_167062.jpg` | RivaGAN | GPU | GPU | 0,895245 | 0,051264 | 0/12 |
| `bsds_229036.jpg` | RivaGAN | CPU | Nenhum | 0,864932 | 0,087309 | 0/12 |
| `bsds_229036.jpg` | RivaGAN | GPU | CPU | 0,865584 | 0,087530 | 0/12 |
| `gerada_008.png` | DWT | CPU | Nenhum | 0,874780 | 0,055955 | 0/12 |
| `gerada_008.png` | DWT | GPU | CPU e GPU | 0,875205 | 0,055053 | 0/12 |

Todas as marcas inseridas foram confirmadas nas entradas. Só a entrada com TrustMark Q deu positivo para esse leitor. Nenhuma imagem de controle deu positivo para Q. Um sinal de Q em um ensaio com outra marca reprova a saída no critério conjunto, mesmo sem identificação da origem.

Em três das quatro saídas geradas na GPU, o SSIM aumentou e o LPIPS caiu em relação a 0.3.7. Em `gerada_008.png` com TrustMark Q, o SSIM passou de 0,934841 para 0,934749 e o LPIPS de 0,039648 para 0,039683. Apesar da pequena queda de fidelidade entre versões, as duas medidas ficaram dentro dos limites.

### Ajuste e protocolo

O ajuste usa a textura e o contraste da luminância já medidos na entrada. Somente no perfil mais forte, o programa interpola a atenuação anterior em direção a 1,6% conforme aumentam a textura ou o contraste. O peso depende ainda do SSIM e do LPIPS da primeira proposta aprovada. O programa só troca essa proposta se, após o arredondamento, o SSIM subir e o LPIPS cair. Veja os [intervalos e os campos do relatório](operacao.md#limites-do-modo-completo).

O plugin produz os pixels antes da leitura de marcas. Os resultados dos leitores na bateria anterior orientaram a escolha dos parâmetros globais. Por isso, as 930 entradas anteriores contam como regressão. A prova inédita ficou separada até o registro dos hashes do código.

### Resultados na máquina com GPU (RTX 5070)

A tabela cobre o processamento na GPU. Os leitores de TrustMark Q e o LPIPS-Alex v0.1 rodaram nos dois dispositivos sobre cada PNG. Os extremos incluem as entradas excluídas da eficácia e a maior medida de LPIPS nas conferências. Os testes exigiram SSIM maior que 0,85, LPIPS menor que 0,10, pixels alterados, PNG íntegro e leituras negativas, inclusive para mensagens invertidas nos testes por bits.

| Grupo | Processadas | Excluídas | 0.3.7 | 0.3.8 | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|
| Histórico | 370 | 8 | 362/362 | 362/362 | 0,850249 | 0,098952 |
| Bateria ampliada | 400 | 5 | 395/395 | 395/395 | 0,852934 | 0,099921 |
| Prova de 0.3.6 | 80 | 0 | 80/80 | 80/80 | 0,854228 | 0,096380 |
| Prova de 0.3.7 | 80 | 2 | 74/78 | 78/78 | 0,854434 | 0,099156 |
| Regressão total | 930 | 15 | 911/915 | 915/915 | 0,850249 | 0,099921 |
| Prova inédita | 80 | 3 | 74/77 | 74/77 | 0,854424 | 0,099728 |

O teste conferiu os hashes das entradas e saídas anteriores. Das 930 saídas, 160 mudaram entre versões. As 18 pendências do lote original passaram novamente. Nenhuma das 911 entradas anteriormente aprovadas regrediu. As 15 exclusões seguem os mesmos controles de validade da versão anterior.

A CPU processou as três imagens com quatro marcas cada (12/12) e os 18 casos críticos de versões anteriores (18/18). O SSIM mínimo foi 0,854787 e o LPIPS máximo nas conferências foi 0,094889. Esses casos já fazem parte da regressão na GPU. A CLI e a API reproduziram byte a byte as 22 saídas testadas por essas interfaces, inclusive com nomes de arquivos trocados.

### Prova com novas fontes

O sorteio selecionou dez das 30 fotos ainda disponíveis do conjunto de teste do [BSDS300 de Berkeley](https://www2.eecs.berkeley.edu/Research/Projects/CS/vision/bsds/), em ordem de SHA-256 de `chave/caminho`, com a chave `308517b5532087fdb6a31a47b60b538f`. A amostra também incluiu dez imagens geradas com SD-Turbo a partir da semente `8826832`. O teste comparou os hashes dos arquivos e dos pixels em 512 × 512 com as 280 fontes anteriores. As duas versões processaram as mesmas entradas marcadas com a semente `31199ee4592ea281cc6842e310924754`.

| Família | 0.3.7 | 0.3.8 |
|---|---:|---:|
| TrustMark Q | 17/17 | 17/17 |
| Stable Signature | 19/20 | 19/20 |
| RivaGAN | 19/20 | 19/20 |
| DWT | 19/20 | 19/20 |

A prova excluiu três entradas da família TrustMark Q porque o leitor já sinalizava as imagens de controle de `bsds_108070.jpg`, `gerada_003.png` e `gerada_008.png`. Entre os 77 casos válidos, as duas versões falharam nos mesmos três. Em dois deles, as versões produziram PNGs idênticos.

A última coluna mostra o resultado da repetição com todo o processamento na CPU. O resultado original na GPU permanece no cálculo.

| Foto | Marca inserida | Motivo | SSIM na GPU | LPIPS na GPU | Repetição na CPU |
|---|---|---|---:|---:|---|
| `gerada_000.png` | Stable Signature | TrustMark Q na CPU e na GPU | 0,898436 | 0,042984 | Passou |
| `gerada_008.png` | RivaGAN | Inversão | 0,865312 | 0,085132 | Passou |
| `bsds_19021.jpg` | DWT | TrustMark Q na CPU e na GPU | 0,859753 | 0,095899 | Passou |

O TrustMark Q sinalizou as saídas de `gerada_000.png` e `bsds_19021.jpg` em todas as 12 releituras de cada PNG. Controles e entradas marcadas ficaram negativos para Q nesses dois casos. Para a nova `gerada_008.png` com RivaGAN, o leitor acertou 4 dos 32 bits. A inversão acertou 28 de 32 e excedeu o limiar de 85%. A repetição com processamento na CPU acertou 6 bits, com 26 de 32 após a inversão.

Os nomes das imagens geradas se repetem entre lotes. A fonte de `gerada_008.png` das quatro pendências tem SHA-256 iniciado por `52fbf2cc9c25`. A imagem homônima da nova amostra tem prefixo `a157bd643aea`.

Os resultados descrevem as amostras, os modelos e os leitores avaliados. Leituras negativas não garantem a ausência de outras marcas.

## Modo cego da versão 0.3.7

As duas pendências de 0.3.6 passaram em 0.3.7. As saídas geradas na CPU já tinham leitura negativa. O problema aparecia nas saídas geradas na GPU. Na primeira foto, os dois leitores de TrustMark Q davam positivo. Na segunda, só o leitor da GPU detectava sinal.

### Processamento integral das duas entradas

A coluna de processamento identifica onde o programa executou a difusão, a composição e o LPIPS. A quarta coluna mostra quais leitores sinalizaram o PNG de 0.3.6. As demais medições correspondem à versão 0.3.7.

| Foto | Marca inserida | Processamento | Leitor positivo em 0.3.6 | SSIM | LPIPS | Releituras positivas em 0.3.7 |
|---|---|---|---|---:|---:|---:|
| `bsds_43074.jpg` | Stable Signature | CPU | Nenhum | 0,927292 | 0,057854 | 0/12 |
| `bsds_43074.jpg` | Stable Signature | GPU | CPU e GPU | 0,927815 | 0,058323 | 0/12 |
| `bsds_285079.jpg` | DWT | CPU | Nenhum | 0,854831 | 0,082543 | 0/12 |
| `bsds_285079.jpg` | DWT | GPU | GPU | 0,854806 | 0,081279 | 0/12 |

Para cada PNG, a prova repetiu a leitura do TrustMark Q três vezes na RTX 5070 e nove no Core Ultra 9 285K, com uma, duas e quatro threads. O controle e a entrada marcada de cada foto também ficaram negativos para TrustMark Q. Os leitores das marcas inseridas confirmaram presença nas entradas e ficaram abaixo do limiar nas saídas. A presença de um sinal de outra família não identifica sua origem.

Com a GPU, o SSIM de `bsds_43074.jpg` passou de 0,929625 para 0,927815 e o LPIPS de 0,057448 para 0,058323. Houve uma pequena perda de fidelidade em relação à versão anterior. Em `bsds_285079.jpg`, o SSIM subiu de 0,853430 para 0,854806 e o LPIPS caiu de 0,081625 para 0,081279. As duas saídas permaneceram dentro dos limites estritos.

### Refinamento por qualidade

O modo cego pode reduzir a correção uma vez antes do arredondamento e conserva a primeira composição aprovada para comparar as duas opções. A parcela perceptual diminui linearmente entre LPIPS de 0,055 e 0,060. A parcela estrutural parte de 1,6% no limite inferior de SSIM e chega a zero em 0,855. O programa usa a maior das parcelas e conserva a proteção de bordas por contraste. O ajuste só substitui a primeira proposta se o SSIM subir e o LPIPS cair em relação a essa proposta, com pixels efetivamente alterados. O plugin não consulta detectores, marcas, nomes de arquivos ou mensagens para decidir qual imagem entregar.

### Bateria de regressão e prova inédita

A regressão voltou a processar os 850 PNGs marcados anteriores. A conferência verificou os hashes das entradas, as leituras iniciais, os controles das provas pareadas, a estrutura do PNG final e as métricas contra a entrada marcada. Nas provas por bits, a leitura direta e a inversa devem ficar abaixo de 85%. O DWT operacional e o TrustMark Q devem ficar negativos. A aprovação exige SSIM acima de 0,85 e LPIPS-Alex v0.1 abaixo de 0,10, sem arredondar. Os extremos da tabela incluem todas as saídas de cada grupo.

| Grupo | Processadas | Excluídas | 0.3.6 | 0.3.7 | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|---:|
| Histórico | 370 | 8 | 362/362 | 362/362 | 0,850249 | 0,099403 |
| Bateria ampliada | 400 | 5 | 395/395 | 395/395 | 0,852934 | 0,099921 |
| Prova de 0.3.6 | 80 | 0 | 78/80 | 80/80 | 0,854228 | 0,096360 |
| Regressão total | 850 | 13 | 835/837 | 837/837 | 0,850249 | 0,099921 |
| Prova inédita | 80 | 2 | 74/78 | 74/78 | 0,854434 | 0,099151 |

A GPU processou todos os grupos da tabela. A conferência repetiu o LPIPS e as leituras do TrustMark Q na CPU e na GPU. A regressão manteve as 13 exclusões de controle e todas as 835 aprovações anteriores. Apenas 62 das 850 saídas mudaram de uma versão para a outra. As 18 entradas originais fazem parte do histórico. O ajuste usou esses casos conhecidos. A prova inédita abaixo mede o desempenho fora do conjunto de ajuste.

Uma execução adicional na CPU repetiu as duas fotos com as quatro marcas, mais as dez pendências já resolvidas na versão anterior. As 18 entradas passaram nos dois dispositivos. A CLI e a API processaram os mesmos arquivos com nomes diferentes e produziram PNGs idênticos, byte a byte, aos do processamento em GPU.

### Amostra separada após o ajuste

O teste reservou dez fotos do conjunto de teste do [BSDS300 de Berkeley](https://www2.eecs.berkeley.edu/Research/Projects/CS/vision/bsds/) e dez imagens geradas com SD-Turbo. A verificação comparou os hashes dos arquivos e dos pixels normalizados em 512 × 512 com 260 fontes anteriores. O sorteio considerou as 40 fotos ainda disponíveis, ordenadas pelo SHA-256 de `chave/caminho`. A chave foi `b65f722ed13eda3542d236eb58999694`, a semente inicial de geração foi `517590580` e a semente das marcas foi `4a019e5c6af79856076e4f7e99acc19c`. A prova aplicou quatro marcas por fonte e repetiu as mesmas entradas na versão anterior.

| Família | 0.3.6 | 0.3.7 |
|---|---:|---:|
| TrustMark Q | 17/18 | 17/18 |
| Stable Signature | 20/20 | 20/20 |
| RivaGAN | 18/20 | 18/20 |
| DWT | 19/20 | 19/20 |

A prova excluiu `bsds_69020.jpg` e `gerada_000.png` no ensaio de TrustMark Q porque o leitor sinalizou as imagens de controle antes da inserção. O TrustMark Q sinalizou quatro saídas em três imagens. As quatro entradas passaram quando o teste repetiu o processamento integral na CPU.

As duas versões produziram PNGs idênticos nos quatro casos abaixo. As duas colunas de leituras contam quantas vezes o TrustMark Q sinalizou cada PNG gerado na GPU. As métricas nas últimas colunas correspondem à repetição com geração na CPU.

| Foto | Marca inserida | Leitor CPU | Leitor GPU | SSIM na repetição | LPIPS na repetição |
|---|---|---:|---:|---:|---:|
| `gerada_008.png` | TrustMark Q | 0/9 | 3/3 | 0,934199 | 0,039009 |
| `bsds_167062.jpg` | RivaGAN | 0/9 | 3/3 | 0,891225 | 0,051829 |
| `bsds_229036.jpg` | RivaGAN | 9/9 | 0/3 | 0,860626 | 0,088382 |
| `gerada_008.png` | DWT | 9/9 | 3/3 | 0,873461 | 0,056348 |

Na entrada de `gerada_008.png` com TrustMark Q, o texto lido na saída diferia da mensagem inserida. A presença de qualquer sinal foi suficiente para reprovar o caso.

As repetições de diagnóstico na CPU não substituem a saída da prova em GPU. A amostra ficou fora da calibração. Os resultados valem para as imagens, modelos e leitores avaliados. Uma leitura negativa não comprova ausência de todas as marcas.

## Modo cego da versão 0.3.6

As dez entradas que falhavam com TrustMark Q em 0.3.5 passaram em 0.3.6. O teste repetiu o processamento completo de cada entrada na CPU Intel Core Ultra 9 285K e na GPU RTX 5070. Os leitores de ambos os dispositivos conferiram as 20 saídas. Em cada PNG houve ainda três releituras na GPU e três para cada configuração de CPU com uma, duas e quatro threads. As 240 releituras foram negativas.

### As dez pendências

As entradas correspondem a nove imagens. A prova usa `gerada_025.png` com duas marcas diferentes. A coluna de 0.3.5 identifica o dispositivo que acusou presença na saída antiga gerada em GPU. Apenas três entradas receberam TrustMark Q de propósito. O leitor sinalizou uma mensagem diferente nas respectivas saídas e indicou presença em outras sete saídas com marcas de outras famílias. Uma leitura positiva isolada não prova que a mensagem original sobreviveu.

| Arquivo | Marca inserida | Q positivo em 0.3.5 | SSIM CPU | LPIPS CPU | SSIM GPU | LPIPS GPU |
|---|---|---|---:|---:|---:|---:|
| `gerada_007.png` | TrustMark Q | GPU | 0,910408 | 0,039919 | 0,911539 | 0,039932 |
| `gerada_020.png` | TrustMark Q | CPU e GPU | 0,944344 | 0,032253 | 0,944121 | 0,032203 |
| `gerada_025.png` | TrustMark Q | CPU e GPU | 0,958817 | 0,020120 | 0,959084 | 0,020884 |
| `bsds_69040.jpg` | Stable Signature | CPU e GPU | 0,935688 | 0,052080 | 0,935010 | 0,052888 |
| `gerada_017.png` | Stable Signature | CPU e GPU | 0,860340 | 0,045473 | 0,861147 | 0,043345 |
| `gerada_040.png` | Stable Signature | CPU | 0,936389 | 0,030678 | 0,935274 | 0,031653 |
| `gerada_044.png` | RivaGAN | CPU e GPU | 0,899839 | 0,033749 | 0,899856 | 0,033118 |
| `bsds_143090.jpg` | DWT | CPU e GPU | 0,892850 | 0,047651 | 0,893306 | 0,048069 |
| `gerada_000.png` | DWT | CPU e GPU | 0,893798 | 0,048396 | 0,893833 | 0,050709 |
| `gerada_025.png` | DWT | CPU | 0,906429 | 0,048121 | 0,906722 | 0,050361 |

A CLI e a API receberam as dez entradas com nomes diferentes e produziram os mesmos bytes da execução em GPU. (Desde a 0.6.0 isso exige passar a mesma semente, porque o padrão é sorteado.) Os hashes comparam as interfaces no mesmo dispositivo. A CPU e a GPU usam geradores e precisões diferentes. Mesmo com a mesma semente, os pixels podem variar.

### Critério e ajuste

A composição guiada pode reduzir o resíduo em até 1,8% antes da quantização, sem repetir a difusão. O limite de cor deve ser de pelo menos 14 e o LPIPS da proposta aprovada deve ficar abaixo de 0,06. No perfil mais forte a parcela inicial passa linearmente de zero a 0,4% entre SSIM de 0,885 e 0,890. Os demais perfis elegíveis partem de 0,4%. Entre 0,90 e 0,91 entra uma parcela adicional de até 1,4%. O fator total cai linearmente até zero entre 60 e 72 níveis de contraste. O plugin mantém o primeiro resultado se o refinamento não melhorar as duas métricas ou se os pixels voltarem a coincidir com a entrada.

O ajuste usou as medições anteriores, inclusive as dez falhas. Na execução, o plugin não recebe o nome do arquivo, a marca, a chave ou a resposta dos leitores. O protocolo exige uma leitura inicial válida, controle sem a marca na prova pareada, mudança real dos pixels, PNG válido, SSIM > 0,85 e LPIPS-Alex v0.1 < 0,10 contra a entrada marcada. Também exige leitura final negativa na família testada, sem inversão nos ensaios por bits, DWT operacional negativo e TrustMark Q negativo em CPU e GPU. O teste original das 20 entradas duplamente marcadas confere os dois sinais na entrada e rejeita também a inversão DWT na saída.

### Baterias completas

A GPU processou as entradas das baterias completas. O teste verificou os hashes das entradas anteriores, releu entradas e controles, conferiu a estrutura dos PNGs e recalculou a qualidade. Os extremos abaixo consideram todas as saídas do respectivo lote, inclusive as excluídas por controle. O cálculo usa a precisão completa. A tabela mostra seis casas decimais.

| Grupo | Saídas | Exclusões | Aprovadas / válidas | SSIM mínimo | LPIPS máximo |
|---|---:|---:|---:|---:|---:|
| Histórico | 370 | 8 | 362/362 | 0,850249 | 0,099403 |
| Bateria ampliada | 400 | 5 | 395/395 | 0,850321 | 0,099921 |
| Regressão total | 770 | 13 | 757/757 | 0,850249 | 0,099921 |
| Prova inédita | 80 | 0 | 78/80 | 0,850588 | 0,096360 |

Nas 770 entradas anteriores, a aprovação subiu de 747/757 para 757/757 casos válidos sem regressões. As 13 exclusões de controle permanecem iguais. Os 18 casos originais fazem parte do histórico. O refinamento melhorou simultaneamente as duas métricas em 315 saídas. A conferência do LPIPS nos dois dispositivos atingiu no máximo 0,099921 na regressão.

### Prova após o ajuste

A amostra reservada contém dez fotos do conjunto de teste do [BSDS300 de Berkeley](https://www2.eecs.berkeley.edu/Research/Projects/CS/vision/bsds/) e dez imagens geradas com SD-Turbo. A verificação comparou os hashes dos arquivos e dos pixels normalizados em 512 × 512 com 240 fontes anteriores. O sorteio de fotos usou a ordem dos hashes SHA-256 de `chave/caminho` entre as 50 fotos ainda disponíveis. A chave de ordenação foi `45a6846ac9d178a65ce379712c9297c3`, a semente inicial de geração foi `459326423` e a semente de marcas foi `1abbf53a5358e12cb9aa67ce756c8453`. O comando `python -m bateria.prova` aplicou quatro marcas por fonte.

A prova inédita teve 80 casos válidos. Na amostra inédita, o TrustMark Q sinalizou `bsds_43074.jpg` com Stable Signature na CPU e na GPU e `bsds_285079.jpg` com DWT apenas na GPU. O mesmo ensaio em 0.3.5 aprovou 78/80. Com Stable Signature, `bsds_285079.jpg` passou a ser aprovada e `bsds_43074.jpg` passou a falhar. Com DWT, `bsds_285079.jpg` produziu o mesmo PNG nas duas versões. A versão ficou fixa durante toda a prova.

| Foto | Marca inserida | Acertos após processamento | Q positivo na CPU | Q positivo na GPU | SSIM | LPIPS |
|---|---|---:|---:|---:|---:|---:|
| `bsds_43074.jpg` | Stable Signature | 29/48 | 9/9 | 3/3 | 0,929625 | 0,057448 |
| `bsds_285079.jpg` | DWT | 58/96 | 0/9 | 3/3 | 0,853430 | 0,081625 |

Nas duas fotos, o TrustMark Q deu negativo nas 12 releituras do controle e nas 12 da entrada marcada. O sinal apareceu só no PNG de saída. As marcas inseridas ficaram abaixo do limiar nas duas fotos. Os resultados descrevem estes arquivos e leitores. A regressão mede o comportamento sobre casos conhecidos e a amostra reservada é a referência para imagens inéditas.

## Modo cego da versão 0.3.5

O TrustMark Q deixou de sinalizar a saída de `gerada_009.png` do lote de RivaGAN de 0.3.4. O modo cego aprovou 322/322 casos históricos válidos e 40/40 na prova com fontes reservadas para esta versão. Os resultados valem para as imagens, mensagens e leitores avaliados.

### Caso de regressão

A prova inseriu RivaGAN. O leitor de TrustMark Q sinalizou apenas a saída anterior nesse caso. Essa leitura isolada não identifica a origem do sinal. O hash da entrada marcada é `9afb30e64b05980d37d066202e3c4d8f50231dd3fea6ddbe16f8d3f21ba162ba`. A CLI, a API e a bateria processaram os mesmos pixels com nomes diferentes. As três produziram o PNG com hash `4a09c1151d5fde81c11d62813652bb135f37bb0b90d4ade1723dd1c9b33db465`.

| Arquivo | TrustMark Q na GPU e CPU | Acertos do RivaGAN | SSIM | LPIPS |
|---|---|---:|---:|---:|
| Controle sem inserção | Negativo | 19/32 | — | — |
| Entrada marcada | Negativo | 32/32 | — | — |
| Saída de 0.3.4 | Detectado | 15/32 | 0,884830 | 0,026375 |
| Saída de 0.3.5 | Negativo | 15/32 | 0,885873 | 0,026154 |

As duas métricas comparam cada PNG à entrada marcada. O DWT operacional deu negativo nas duas saídas. A nova saída passou nas três repetições do TrustMark Q na GPU e nas nove na CPU, com uma, duas e quatro threads. O caso `gerada_000.png` de RivaGAN da prova de 0.3.3 manteve 25 de 32 acertos.

### Ajuste e verificação

Na primeira proposta com guia VAE, o ganho de detalhe de luminância permanece em 0,72 até o contraste de 56 níveis. Cai linearmente até 0,68 em 72 níveis e fica nesse valor acima disso. A imagem do caso de regressão mediu contraste de 65,827927 e usou ganho de 0,695430. Uma redução maior gerou novas leituras de TrustMark Q em outros casos históricos durante a triagem e foi descartada.

O leitor de TrustMark Q na CPU também sinalizou a saída anterior de `text.png` no lote de DWT, embora ela passasse na GPU. Para suavizar a redistribuição de cor em torno dos limites de textura, a versão 0.3.5 usa a curva cúbica `t²(3 − 2t)`, com `t = (6 − textura) / 2` limitado ao intervalo de zero a um. O ganho transferido continua entre zero e 0,10. A curva tem inclinação nula nas duas extremidades. O caso `text.png` passou nas 12 releituras. O ajuste de cor não alterou a saída de `gerada_009.png`, cuja textura ficou acima de seis.

A composição recebe os pixels da entrada e as duas reconstruções. A escolha exige pixels diferentes, SSIM estritamente acima de 0,85 e LPIPS-Alex v0.1 estritamente abaixo de 0,10. Os leitores avaliam o PNG depois da escolha. As mensagens, os nomes dos arquivos e as leituras ficam fora da seleção.

### Resultados na máquina com GPU (RTX 5070)

Os sete primeiros lotes são históricos. A nova versão mudou 90 de 330 saídas. Entre as saídas que mudaram, 82 tiveram SSIM maior e 84 tiveram LPIPS menor. As 18 imagens do conjunto original passaram novamente. O oitavo lote usou dez fontes novas com cada marca inserida em separado. Os hashes das entradas marcadas coincidiram entre as versões em todos os 370 pares.

| Lote | Saídas | Aprovados em 0.3.4 | Aprovados em 0.3.5 | Menor SSIM | Maior LPIPS |
|---|---:|---:|---:|---:|---:|
| Inicial com duas marcas | 20 | 20/20 | 20/20 | 0,850217 | 0,088979 |
| Prova de 0.3.0 | 60 | 59/59 | 59/59 | 0,850249 | 0,097512 |
| Prova de 0.3.1 | 80 | 78/78 | 78/78 | 0,850898 | 0,096880 |
| Prova de 0.3.2 | 40 | 40/40 | 40/40 | 0,853486 | 0,097444 |
| Complementar de 0.3.3 | 80 | 79/79 | 79/79 | 0,850670 | 0,097291 |
| Prova de 0.3.3 | 40 | 36/36 | 36/36 | 0,857608 | 0,099403 |
| Prova de 0.3.4 | 10 | 9/10 | 10/10 | 0,853070 | 0,077381 |
| Prova de 0.3.5 | 40 | 40/40 | 40/40 | 0,852209 | 0,097621 |
| Total | 370 | 361/362 | 362/362 | 0,850217 | 0,099403 |

A eficácia considera apenas pares com controle negativo, sinal inicial reconhecido e mensagem de entrada confirmada quando aplicável. A medição de qualidade inclui os 8 pares excluídos da análise de eficácia. O critério conjunto usa TrustMark Q na GPU, DWT operacional, a prova específica da família, a verificação de inversão e a qualidade do arquivo. Uma falha de leitura nunca conta como sinal negativo.

| Prova de 0.3.5 | Aprovados em 0.3.4 | Aprovados em 0.3.5 |
|---|---:|---:|
| TrustMark Q | 10/10 | 10/10 |
| Stable Signature | 10/10 | 10/10 |
| RivaGAN | 10/10 | 10/10 |
| DWT | 10/10 | 10/10 |

A leitura direta do TrustMark Q na CPU concordou com a GPU em 370/370 saídas de 0.3.5. Ao exigir também leitura negativa na CPU, o resultado histórico passou de 319/322 em 0.3.4 para 322/322 em 0.3.5. Na versão anterior, a CPU também sinalizou `0_027.png` com TrustMark Q e `text.png` com DWT. A versão 0.3.5 passou em 40/40 novos casos.

A execução direta do modelo ONNX do RivaGAN conferiu as 100 entradas e 100 saídas dessa família. O leitor TorchScript de Stable Signature confirmou as 270 classificações do ONNX nas fontes, entradas e saídas. Houve diferença de um bit no controle de `real_015.png` nas duas versões. O TorchScript leu 25 de 48 e o ONNX leu 24 de 48. Ambos deram negativo.

Os 145 testes automatizados passaram. A bateria de desenvolvimento completou 100 processamentos em cinco modos, com 20 PNGs do modo completo idênticos aos da CLI.

Os resultados medem esta amostra. A versão anterior também passou nos 40 casos novos. O ganho de eficácia no protocolo original ocorreu na série histórica.

### Como repetir

Para o caso de `gerada_009.png`, repita a [prova adicional de 0.3.4](#reprodução-da-prova-adicional). Confira o hash da entrada marcada antes de comparar versões. Para a prova nova, use o [ambiente de avaliação](#reprodução) com os pesos locais. Reúna as 130 fontes históricas com nomes distintos em `dados/historicas035`. A geração com SD-Turbo pode variar em outro ambiente. Para uma comparação exata, mantenha os PNGs originais e confira os hashes do protocolo.

```bash
.venv/bin/python -c "from pathlib import Path; from bateria.rodar import gerar; gerar(10, Path('dados/ineditas035'), 510123)"
.venv/bin/python -m bateria.prova dados/ineditas035 --desenvolvimento dados/historicas035 --semente 0583354cffb31e3218475c66ccb471d0 --familias trustmark stable_signature rivagan dwt_novo
```

## Modo cego da versão 0.3.4

A versão 0.3.4 resolveu o caso `gerada_000.png` da prova de 0.3.3. Os 312 casos históricos válidos passaram. Em dez fontes inéditas, o RivaGAN ficou abaixo do limiar nas dez saídas. O critério conjunto aprovou 9/10 porque o TrustMark Q sinalizou uma saída em ambas as versões.

### Imagem que motivou o ajuste

Usamos a entrada marcada com SHA-256 `fb6b6249da1b2da50d8109b87de2dfc3eead18929d96638262fb113dee54575c`. Existem outras imagens chamadas `gerada_000.png`. A CLI, a API e a bateria receberam os mesmos pixels sob três nomes diferentes e entregaram o mesmo PNG. Seu SHA-256 é `efab227fa41511d3123c88b7c4c84c4693c42b76e526e368db74d338d7445e16`.

| Arquivo | Acertos do RivaGAN | SSIM | LPIPS |
|---|---:|---:|---:|
| Controle sem inserção | 18/32 | — | — |
| Entrada marcada | 32/32 | — | — |
| Saída de 0.3.3 | 28/32 | 0,876753 | 0,055490 |
| Saída de 0.3.4 | 25/32 | 0,869704 | 0,056849 |

O limiar de 85% exige pelo menos 28 acertos em 32 bits. A prova também reprova a mensagem invertida com esse grau de correspondência. A saída de 0.3.4 ficou em 78,125% na leitura direta e 21,875% na invertida. Os leitores operacionais de TrustMark Q e DWT ficaram negativos. As duas métricas de qualidade perderam margem nessa imagem e cumpriram os limites estritos contra a entrada marcada.

### Como a composição mudou

O modo cego com guia VAE mede a textura pela raiz da média dos quadrados das diferenças de luminância entre pixels vizinhos. Os eixos horizontal e vertical têm o mesmo peso. A escala é de 8 bits. O perfil registra o valor em `textura_luma`.

Em entradas com pouca textura, o programa testa uma opção adicional antes da sequência anterior. Transfere até 0,10 do ganho de detalhe cromático para o ganho de cor. A soma permanece constante. A transferência é máxima até quatro níveis, cai linearmente entre quatro e seis e desaparece a partir de seis. A imagem em análise mediu 3,991879. A opção usa a mesma difusão e o mesmo guia. Se a opção falhar em algum limite de qualidade, a sequência anterior continua disponível.

A seleção exige mudança de pixels, SSIM acima de 0,85 e LPIPS-Alex v0.1 abaixo de 0,10. Os leitores de marcas só recebem o resultado depois da escolha. Os nomes, mensagens e referências sem inserção ficam fora da composição.

### Regressão e prova independente

| Lote | Saídas | Válidos | Aprovados em 0.3.3 | Aprovados em 0.3.4 | Menor SSIM | Maior LPIPS |
|---|---:|---:|---:|---:|---:|---:|
| Inicial com duas marcas | 20 | 20 | 20 | 20 | 0,850217 | 0,088979 |
| Prova de 0.3.0 | 60 | 59 | 59 | 59 | 0,850249 | 0,097512 |
| Prova de 0.3.1 | 80 | 78 | 78 | 78 | 0,850898 | 0,096880 |
| Prova de 0.3.2 | 40 | 40 | 40 | 40 | 0,851238 | 0,097444 |
| Complementar de 0.3.3 | 80 | 79 | 79 | 79 | 0,850670 | 0,097291 |
| Prova de 0.3.3 | 40 | 36 | 35 | 36 | 0,857608 | 0,099403 |
| RivaGAN inédita | 10 | 10 | 9 | 9 | 0,853070 | 0,077381 |

Os seis primeiros lotes orientaram o ajuste global. As 320 entradas marcadas coincidiram byte a byte entre as versões, incluindo as 18 imagens originais. A composição mudou 37 das 320 saídas. As oito exclusões históricas continuaram fora do denominador de eficácia pelos motivos documentados na versão anterior. Todas as 330 saídas entraram na análise de qualidade. O menor SSIM foi 0,850217 e o maior LPIPS foi 0,099403.

Reservamos dez fontes novas com mensagens diferentes para a prova adicional de RivaGAN. Conferimos a ausência de duplicatas pelos hashes de arquivo e pelos pixels normalizados de 130 fontes. Após a primeira rodada, um teste separado da CLI e da API com `gerada_00.png` apontou uma nova leitura de TrustMark Q. Reduzimos o limite superior da transição de oito para seis níveis e repetimos todos os lotes. A saída da integração voltou a coincidir byte a byte com a de 0.3.3. Os resultados da prova adicional já eram conhecidos nessa repetição. O ajuste usou o caso de integração. As dez novas entradas mantiveram os mesmos vereditos. Em `gerada_009.png` do lote inédito, o RivaGAN recuperou 15 de 32 bits nas duas versões. O leitor de TrustMark Q sinalizou apenas o PNG de saída. Esse resultado continua pendente e a leitura isolada não determina a origem do sinal.

Nos sete lotes, o leitor específico de RivaGAN deu negativo sem inversão em 87 dos 87 pares válidos dessa família. O critério conjunto aprovou 86/87 desses pares e 321/322 dos casos válidos de todas as famílias. A execução direta do modelo ONNX confirmou as contagens das 90 entradas e 90 saídas, incluindo os casos excluídos. ONNX e TorchScript concordaram nas 240 classificações de Stable Signature. Esses resultados valem para os leitores e os arquivos testados.

Os 136 testes automatizados passaram. A bateria de desenvolvimento completou 100 processamentos em cinco modos. Os 20 PNGs do modo completo coincidiram com os da CLI.

### Reprodução da prova adicional

Use o [ambiente de prova](#reprodução) e os pesos locais. Geramos as dez fontes com SD-Turbo em uma RTX 5070. A geração pode variar em outro ambiente. Para repetir a medição exata, use as fontes originais e confira os hashes do protocolo. A pasta de desenvolvimento deve reunir as 120 fontes anteriores com nomes distintos.

```bash
.venv/bin/python -c "from pathlib import Path; from bateria.rodar import gerar; gerar(10, Path('dados/ineditas034'), 410123)"
.venv/bin/python -m bateria.prova dados/ineditas034 --desenvolvimento dados/historicas --semente 36d494d876d9d85260734a80d40b20dd --familias rivagan
```

## Modo cego da versão 0.3.3

A versão 0.3.3 resolveu a pendência da versão anterior em `0_037.png`. O histórico teve **197/197 aprovações**. No lote complementar, o resultado após o ajuste foi 79/79. Na prova final, o programa atingiu **35/36**. Esses números descrevem os casos válidos de cada lote.

### Composição e avaliação

Com SD-Turbo, o primeiro perfil passou a transferir menos detalhe do guia VAE. O ganho caiu de 0,76 para 0,72. A intensidade dos tons depende do contraste da entrada, medido pelo desvio padrão da luminância na resolução de trabalho. Até 16 níveis, o ganho é 1,00. Entre 16 e 24, ele cai de forma linear até 0,85. Acima de 24, fica em 0,85. No terceiro perfil, o ganho de cor passou de 1,05 para 0,95. Essas alterações valem para todas as entradas com guia.

A seleção das propostas mantém três requisitos. A imagem precisa mudar, o SSIM deve superar 0,85 e o LPIPS-Alex v0.1 deve ficar abaixo de 0,10 em relação à entrada marcada. A ordem dos perfis é fixa. O modelo recebe apenas os pixels. Os leitores avaliam o PNG depois da escolha. Na bateria, o campo `rastreio_sinais` mostra se a referência sem a marca de teste ou a entrada marcada já acionava os leitores operacionais que sinalizaram a saída. Uma leitura isolada na saída continua reprovando o caso. Uma falha do leitor nunca conta como leitura negativa.

### Resultados na máquina com GPU (RTX 5070)

| Lote | Saídas | Válidos | Aprovados em 0.3.2 | Aprovados em 0.3.3 | Menor SSIM | Maior LPIPS |
|---|---:|---:|---:|---:|---:|---:|
| Inicial com duas marcas | 20 | 20 | 20 | 20 | 0,850217 | 0,088979 |
| Prova de 0.3.0 repetida | 60 | 59 | 59 | 59 | 0,850249 | 0,097512 |
| Prova de 0.3.1 repetida | 80 | 78 | 78 | 78 | 0,850898 | 0,096880 |
| Prova de 0.3.2 repetida | 40 | 40 | 39 | 40 | 0,851238 | 0,097444 |
| Complementar após ajuste | 80 | 79 | 75 | 79 | 0,850670 | 0,097291 |
| Prova final | 40 | 36 | 34 | 35 | 0,857608 | 0,099403 |

- Em `0_037.png`, o leitor de Stable Signature passou de 47 para 25 acertos em 48 bits. TrustMark Q e DWT deram resultado negativo no PNG. O SSIM foi 0,937783 e o LPIPS foi 0,043472.
- As 18 pendências originais fazem parte do lote inicial. O resultado foi 18/18. Em `real_003.png`, o SSIM passou de 0,868267 para 0,854166 e o LPIPS de 0,074583 para 0,078236. As duas métricas pioraram nesse caso, dentro dos limites exigidos.
- Na repetição do lote complementar, o RivaGAN recuperou 17 de 32 bits em `grass.png` e 17 de 32 em `gerada_006.png`. O leitor TrustMark Q deixou de sinalizar o segundo PNG.
- A qualidade ficou dentro dos limites em 320 das 320 saídas. O menor SSIM foi 0,850217 e o maior LPIPS foi 0,099403. As médias foram 0,890585 e 0,048935, respectivamente. A referência das métricas é a entrada marcada.

### Separação dos lotes

Os quatro lotes históricos somaram 200 entradas. Usamos esses casos para comparar ajustes globais. Em seguida, uma primeira configuração com o ganho de detalhe reduzido aprovou **77 dos 79 casos válidos** do lote complementar. Naquele teste, em `grass.png`, o RivaGAN recuperou apenas 3 dos 32 bits na orientação esperada e 29 na orientação invertida. Em `gerada_006.png`, o TrustMark Q sinalizou apenas a saída do teste de RivaGAN. O controle sem marca de `moon.png` acionou o TrustMark Q, o que invalidou a entrada dessa família.

Incorporamos o lote complementar ao ajuste de tons e cor. A tabela mostra a repetição com a configuração final. As linhas de histórico e de ajuste medem regressões. A prova final reservou outras dez fontes antes do último ajuste. Comparamos os pixels RGB após orientação e recorte para 512 × 512 e os hashes dos arquivos para verificar que as 120 fontes eram distintas. Cada uma das dez fontes finais gerou quatro entradas. A amostra tem dez fontes distintas e quatro observações pareadas por fonte. Os leitores e as famílias eram conhecidos e a chave do decodificador SD2 era fixa.

| Prova final com dez fontes reservadas | Aprovados em 0.3.2 | Aprovados em 0.3.3 |
|---|---:|---:|
| TrustMark Q | 9/10 | 10/10 |
| RivaGAN | 8/9 | 8/9 |
| Stable Signature | 7/7 | 7/7 |
| DWT com mensagens novas | 10/10 | 10/10 |

O único caso válido pendente foi `gerada_000.png` no grupo RivaGAN da prova final.

Excluímos os seguintes casos do cálculo de eficácia. Eles continuam na medição de qualidade.

- Prova de 0.3.0 repetida, RivaGAN, `real_017.png`. Sinal inicial insuficiente com 26 de 32 bits.
- Prova de 0.3.1 repetida, RivaGAN, `0_026.png`. Sinal inicial insuficiente com 25 de 32 bits.
- Prova de 0.3.1 repetida, Stable Signature, `0_026.png`. Sinal inicial insuficiente com 40 de 48 bits.
- Complementar após ajuste, TrustMark Q, `moon.png`. Controle positivo.
- Prova final, Stable Signature, `cell.png`. Sinal inicial insuficiente com 22 de 48 bits.
- Prova final, Stable Signature, `clock_motion.png`. Sinal inicial insuficiente com 24 de 48 bits.
- Prova final, Stable Signature, `text.png`. Sinal inicial insuficiente com 37 de 48 bits.
- Prova final, RivaGAN, `clock_motion.png`. Sinal inicial insuficiente com 27 de 32 bits.

No teste de RivaGAN com `gerada_000.png`, a leitura direta do modelo confirmou 18 de 32 bits no controle, 32 na entrada e 28 na saída. A correspondência final foi de 87,5%, acima do limiar de 85%. A versão anterior também registrou 28 acertos no mesmo caso. A saída da versão 0.3.3 teve SSIM de 0,876753 e LPIPS de 0,055490. Na repetição histórica, `real_012.png` teve 27 de 32 acertos (84,375%). Um único bit separa essas classificações. A configuração ficou fixa durante toda a prova final.

Reabrimos todos os PNGs, validamos a estrutura e recalculamos SSIM, LPIPS e as leituras operacionais. As entradas marcadas coincidiram byte a byte entre as versões. Na verificação adicional de Stable Signature, ONNX e TorchScript concordaram nas 240 classificações, com uma diferença na contagem de bits. Uma execução direta do modelo ONNX do RivaGAN confirmou as leituras das 80 entradas e das 80 saídas. Os 128 testes passaram e a bateria de desenvolvimento completou 100 processamentos em cinco modos. Os 20 PNGs do modo completo coincidiram com os da CLI. A API e a CLI produziram o mesmo PNG e as mesmas métricas no teste de integração. Uma leitura negativa só descreve o comportamento dos leitores avaliados.

### Reprodução dos lotes adicionais

Use o [ambiente de prova](#reprodução) e preserve os arquivos originais. O lote complementar utilizou dez exemplos distribuídos com scikit-image 0.26.0 (`astronaut.png`, `camera.png`, `chelsea.png`, `coffee.png`, `coins.png`, `grass.png`, `hubble_deep_field.jpg`, `moon.png`, `motorcycle_left.png` e `rocket.jpg`) e dez imagens de `bateria.rodar.gerar` com semente inicial 317072. O lote final utilizou cinco exemplos distintos (`brick.png`, `cell.png`, `clock_motion.png`, `gravel.png` e `text.png`) e cinco imagens com semente inicial 834111. A geração por GPU pode variar em outro ambiente. Os hashes e as sementes das mensagens fazem parte do protocolo.

Reúna as 90 fontes anteriores em `dados/historicas` e, para a segunda chamada, as 110 fontes de desenvolvimento em `dados/ajuste`. Use um nome distinto por arquivo e mantenha cada lote em uma pasta separada.

```bash
.venv/bin/python -m bateria.prova dados/complementar --desenvolvimento dados/historicas --semente 2478c7b0a341f816c12a6ae7549069f2 --familias trustmark stable_signature rivagan dwt_novo
.venv/bin/python -m bateria.prova dados/final --desenvolvimento dados/ajuste --semente bf8c24431fecfa36be5125f7fd58b9c1 --familias trustmark stable_signature rivagan dwt_novo
```

## Modo cego da versão 0.3.2

A versão 0.3.2 resolveu as dez pendências anteriores. Os 157 casos históricos válidos passaram. **A prova nova teve 39 aprovações em 40 casos**. O único resultado pendente foi uma detecção de TrustMark Q na saída de uma imagem de teste com Stable Signature.

### Implementação

Com SD-Turbo, o modo completo obtém duas referências a partir da mesma entrada. A difusão fornece as variações de luminosidade. Uma passagem determinística pelo autoencoder variacional (VAE) do modelo fornece detalhes, sem nova amostragem de ruído. A composição combina a informação de cor das duas reconstruções e limita gradualmente as variações de tom. As duas etapas compartilham os pesos já instalados. A regeneração direta continua disponível sem o guia. Outros modelos cadastrados conservam a composição da versão 0.3.1.

Apenas o SSIM, o LPIPS e a mudança efetiva de pixels determinam qual proposta será entregue. A ordem dos perfis é fixa e a mesma para todas as imagens. O processamento não recebe nomes, famílias ou chaves de teste. Os leitores operacionais recebem o PNG pronto e podem apontar pendências. O programa não faz outra tentativa com base no veredito.

### Resultados na máquina com GPU (RTX 5070)

| Lote | Saídas | Válidos | Aprovados em 0.3.1 | Aprovados em 0.3.2 | Menor SSIM | Maior LPIPS |
|---|---:|---:|---:|---:|---:|---:|
| Inicial com duas marcas | 20 | 20 | 19 | 20 | 0,850090 | 0,088979 |
| Prova de 0.3.0 repetida | 60 | 59 | 54 | 59 | 0,850249 | 0,096829 |
| Prova de 0.3.1 repetida | 80 | 78 | 74 | 78 | 0,850320 | 0,098959 |
| Prova nova | 40 | 40 | 37 | 39 | 0,856348 | 0,097728 |

Ajustamos os parâmetros globais comparando alternativas nos lotes históricos. Esses lotes medem regressão. A prova nova usou os índices 035 a 039 das duas classes do conjunto de referência, cinco fotos e cinco imagens de IA. Reservamos as dez fontes antes do ajuste, conferimos os hashes e mantivemos a configuração fixa ao processá-las. Cada fonte gerou quatro exemplos. Os 40 casos compartilham dez fontes. A família Stable Signature manteve o decodificador SD2 e a chave pública fixa das versões anteriores.

| Prova nova | Aprovados em 0.3.1 | Aprovados em 0.3.2 | SSIM médio | LPIPS médio |
|---|---:|---:|---:|---:|
| TrustMark Q | 10/10 | 10/10 | 0,8953 | 0,0545 |
| RivaGAN | 9/10 | 10/10 | 0,8692 | 0,0629 |
| Stable Signature | 8/10 | 9/10 | 0,9001 | 0,0423 |
| DWT com mensagens novas | 10/10 | 10/10 | 0,8765 | 0,0574 |

- As 18 imagens originalmente pendentes fazem parte do primeiro lote. As 18 passaram. Em `real_003.png`, os leitores de TrustMark e DWT deram resultado negativo, com SSIM de 0,868267 e LPIPS de 0,074583.
- A entrada `0_037.png` com Stable Signature passou em 0.3.1 e ficou pendente em 0.3.2. Os acertos caíram de 47 para 25 de 48 bits. O TrustMark sinalizou apenas a saída. A fonte sem inserção e a entrada marcada foram negativas nesse leitor. A saída teve SSIM de 0,933826 e LPIPS de 0,047637. Essa leitura isolada não comprova a origem do sinal.
- Três entradas históricas não atingiram o limiar inicial e ficaram fora do cálculo de eficácia. Todas as 200 saídas atingiram SSIM acima de 0,85 e LPIPS abaixo de 0,10 contra a entrada marcada. O SSIM médio foi 0,882382 e o LPIPS médio foi 0,051666.
- Reabrimos os PNGs e recalculamos as duas métricas. Os leitores ONNX e TorchScript concordaram nas 150 classificações de Stable Signature, com uma diferença de contagem em um controle. Nenhum caso válido sinalizou uma mensagem invertida.
- Os 119 testes automatizados passaram. A bateria de desenvolvimento repetiu 100 processamentos em cinco modos. Os 20 resultados do modo completo coincidiram byte a byte com a CLI.

### Reprodução da prova nova

Use o ambiente e os pesos descritos na seção [Reprodução](#reprodução). Coloque apenas as dez fontes reservadas em `dados/ineditas` e as fontes de ajuste em `dados/ajuste`. A semente é combinada com o hash de cada arquivo, por isso os bytes originais são necessários para repetir as mensagens.

```bash
.venv/bin/python -m bateria.prova dados/ineditas --desenvolvimento dados/ajuste --semente 1ac9ae3286dc5a27884273929b4ae607 --familias trustmark stable_signature rivagan dwt_novo
```

Os resultados abaixo documentam as versões anteriores. Seus lotes passaram a integrar o ajuste da versão 0.3.2.

## Modo cego da versão 0.3.1

O modo completo regenera a entrada uma vez. Em seguida, separa a diferença entre as duas imagens em cor, detalhes de luminância e variações mais amplas de luminosidade. Os oito perfis do módulo `semrastro/composicao.py` atenuam a correção em ordem fixa. A composição usa no máximo 1024 pixels no lado maior. Em arquivos maiores, o programa amplia apenas a correção e soma o resultado à entrada em resolução nativa.

O programa seleciona a primeira proposta que altera os pixels e cumpre **SSIM > 0,85 e LPIPS < 0,10**, sem arredondamento. Uma tentativa que atinja exatamente um dos limites reprova. Se não houver proposta aceitável, o relatório indica a pendência. A leitura das marcas acontece depois de definir o PNG. O programa não consulta detectores, mensagens de teste ou fotos sem marca para escolher o resultado.

### Separação e controles

A etapa de ajuste usou 20 arquivos do conjunto de referência, com índices 005 a 009 e 020 a 024 das duas classes. Comparamos alternativas usando as famílias de interesse. As famílias são conhecidas. A prova nova reservou 20 arquivos distintos, dez de IA e dez fotos, com índices 025 a 034. As mensagens RivaGAN, DWT e TrustMark variam por entrada. A chave de Stable Signature continua fixa. As entradas dos quatro grupos derivam das mesmas 20 fontes. Os 80 processamentos são pareados, sem representar 80 fontes independentes.

Para a comparação, processamos os mesmos PNGs marcados com o núcleo da versão 0.3.0 e com a versão 0.3.1. O avaliador de TrustMark Q exige a mensagem de oito caracteres exata na entrada e rejeita qualquer detecção na saída. A prova invalida casos sem sinal inicial suficiente ou com sinal no controle. As demais famílias mantêm o limiar de 85% dos bits e agora rejeitam também 85% de correspondência com a mensagem invertida. Uma leitura negativa da família só conta como aprovação conjunta se o PNG for válido, os pixels mudarem, a qualidade passar e os dois leitores operacionais não registrarem pendência.

### Repetição dos lotes anteriores

| Grupo | Válidos | Aprovados em 0.3.0 | Aprovados em 0.3.1 |
|---|---:|---:|---:|
| RivaGAN | 19 | 1 | 19 |
| Stable Signature | 20 | 6 | 17 |
| DWT com mensagens novas | 20 | 16 | 18 |
| Total da prova anterior | 59 | 23 | 54 |
| TrustMark Q e DWT, 18 entradas históricas em separado | 18 | 7 | 17 |

A prova anterior usa a semente e as fontes da versão 0.3.0. O SSIM médio passou de 0,9121 para 0,8775 e o LPIPS médio passou de 0,0675 para 0,0643. As 60 saídas atingiram as duas metas. Duas saídas DWT antes aprovadas sinalizaram no TrustMark. Em Stable Signature, duas saídas conservaram o sinal original e outra sinalizou no TrustMark.

No lote com duas marcas, os 20 PNGs históricos foram identificados por hash. As duas entradas que já passavam antes da primeira rodada de correções continuam aprovadas. Das 18 restantes, apenas `real_003.png` ainda sinalizou no TrustMark. O menor SSIM foi 0,850518 e o maior LPIPS foi 0,098117. Estes resultados não entram no total da prova nova.

### Prova nova

| Família | Válidos | Aprovados em 0.3.0 | Aprovados em 0.3.1 | SSIM médio em 0.3.1 | LPIPS médio em 0.3.1 |
|---|---:|---:|---:|---:|---:|
| RivaGAN | 19 | 6 | 18 | 0,8730 | 0,0689 |
| Stable Signature | 19 | 6 | 17 | 0,8891 | 0,0619 |
| TrustMark Q | 20 | 9 | 20 | 0,8968 | 0,0646 |
| DWT com mensagens novas | 20 | 17 | 19 | 0,8810 | 0,0661 |

Nas três primeiras famílias, o total passou de 21 para 55 aprovações em 58 casos válidos. Incluindo DWT, passou de 38 para 74 em 78. O leitor recuperou só 25 de 32 bits RivaGAN e 40 de 48 bits Stable Signature na entrada `0_026.png`. Os dois casos foram excluídos da contagem de eficácia. As médias de qualidade usam as 20 saídas por grupo. O menor SSIM das 80 saídas foi 0,851201 e o maior LPIPS foi 0,099633.

RivaGAN continuou detectável em `1_026.png` e Stable Signature em `0_033.png` e `1_034.png`. No grupo DWT, o leitor da mensagem não sinalizou em nenhuma das 20 saídas, mas TrustMark sinalizou em `1_032.png`. Nenhuma mensagem invertida alcançou o limiar na prova nova ou na repetição. O leitor original de Stable Signature e a versão ONNX concordaram nos 120 vereditos de controles, entradas e saídas das duas provas.

A qualidade usa a entrada marcada como referência. A reconstrução usada para inserir Stable Signature também altera a fonte. Nessa família, a distância LPIPS média da saída à fonte sem a marca foi 0,1068 na prova nova. O resultado se aplica à reconstrução com o decodificador público e sua chave fixa, sem inferir eficácia para outras chaves.

### Como repetir a prova da versão 0.3.1

Prepare os mesmos extras e modelos descritos abaixo. Para reproduzir as cargas, coloque os arquivos originais com os índices indicados em cada pasta e mantenha os bytes das fontes. Os nomes podem variar. O identificador usado pelo script é o SHA-256 do arquivo.

```bash
.venv/bin/python -m bateria.prova dados/novas --desenvolvimento dados/ajuste --semente e0f2a3cf8d08704d6bead57399975f85 --familias trustmark rivagan stable_signature dwt_novo
```

As pastas de entrada ficam fora do Git. O processamento compara cada saída com a entrada marcada. A métrica adicional `lpips_fonte` usa a fonte anterior à inserção. O relatório registra o perfil escolhido, todas as tentativas e a leitura final. Os testes não certificam ausência de outros sinais.

## Protocolo da versão 0.3.0

Ajustamos a política de qualidade com 20 imagens de desenvolvimento em `dados/mix`. Para a prova, reservamos outros 20 arquivos do conjunto de referência, dez imagens de IA e dez fotos, com índices 010 a 019 de cada grupo. Esses arquivos já tinham sido usados para avaliar o classificador de origem. A separação nesta prova é em relação à calibração da transformação e às mensagens de teste. O script rejeita hashes de arquivo repetidos entre prova e desenvolvimento.

O experimento recorta cada imagem para 512 × 512 e avalia três famílias separadamente. O portador sem marca é o controle. São 60 pares de entrada e saída, derivados de 20 imagens, e não 60 imagens independentes.

- **DWT-DCT-SVD** usa uma mensagem nova de 96 bits por arquivo. A família já era conhecida. A carga de desenvolvimento é diferente.
- **RivaGAN** usa os modelos ONNX da biblioteca invisible-watermark e mensagens novas de 32 bits.
- **Stable Signature** usa o decodificador público SD2 e o extrator oficial de 48 bits. A chave é a do exemplo oficial. A imagem é reconstruída de um latente VAE do SD-Turbo. É um teste de reconstrução, sem geração nativa de uma cena por SD2.

O processador recebe só a imagem marcada. Faz uma regeneração e testa composições com a entrada em ordem fixa. Os pesos são 1,0, 0,80, 0,65, 0,45 e 0,30. Seleciona a primeira proposta com mudança de pixels, SSIM acima de 0,85 e LPIPS de até 0,10. Se nenhuma atingir a meta, o resultado recebe uma pendência. O processo não devolve a entrada apenas para obter SSIM perfeito. Os leitores são consultados depois de definir o PNG.

A meta de 0,10 é um critério experimental do projeto. Não é um limiar universal de percepção humana. O [LPIPS](https://github.com/richzhang/PerceptualSimilarity) usa AlexNet, pesos de calibração v0.1 e RGB normalizado em [-1, 1]. Quanto menor, menor a distância perceptual. O lado máximo da avaliação é 1024 e o mínimo é 64. Na prova, não houve redimensionamento adicional. A implementação confere o hash do ativo de calibração legado do TorchMetrics 1.9.0 antes da leitura. O SSIM usa o tamanho original da comparação, canais de cor e faixa 255.

## Critério registrado antes da prova

Cada leitor precisa recuperar pelo menos 85% dos bits corretos para sinalizar. A regra é igual para as três famílias e não equivale a calibrar a mesma taxa de falso positivo. Excluímos o caso se a entrada marcada não sinalizou ou se o controle sem inserção sinalizou a mesma carga. Para aprovação conjunta, o leitor da prova deve deixar de sinalizar, as duas metas de qualidade precisam ser atingidas, o PNG deve ser válido e os leitores operacionais não podem registrar pendências. As médias de qualidade usam as 20 saídas de cada grupo, incluindo o caso excluído.

| Marca | Válidos | Leitor da prova negativo depois | Aprovação conjunta | SSIM médio | LPIPS médio |
|---|---:|---:|---:|---:|---:|
| DWT com conteúdo novo | 20 | 18 | 16 | 0,9171 | 0,0658 |
| RivaGAN | 19 | 1 | 1 | 0,9166 | 0,0655 |
| Stable Signature | 20 | 6 | 6 | 0,9026 | 0,0712 |
| Total | 59 | 25 | 23 | 0,9121 | 0,0675 |

O leitor RivaGAN recuperou 26 de 32 bits em uma entrada e esse caso foi excluído. Dois resultados DWT negativos para a mensagem da prova deram sinal no leitor TrustMark, por isso ficaram fora do total conjunto. Não houve sinal nos 60 controles do leitor da respectiva família. O menor SSIM foi 0,8542 e o maior LPIPS foi 0,0992. A fidelidade é medida em relação à entrada marcada. A distância LPIPS média até a fonte sem marca foi 0,0949.

O leitor Stable Signature foi convertido de TorchScript para ONNX porque a instalação principal não inclui o carregador legado. Conferimos as 60 leituras dessa família no leitor original. A contagem de acertos coincidiu em 59 delas. Um controle passou de 24 para 25 acertos entre os dois formatos, sem mudar a classificação. Os resultados da prova não foram usados para ajustar o processamento. Uma próxima rodada de ajuste deve reservar novas imagens e mensagens.

## Reprodução

O diretório de prova precisa conter apenas cópias autorizadas de arquivos PNG ou JPEG diferentes do desenvolvimento. As entradas originais e os pesos ficam fora do Git. Instale os extras da versão conforme o README. Para converter o [extrator Stable Signature](https://github.com/facebookresearch/stable_signature), use Python 3.12, PyTorch 2.10.0 CPU, ONNX 1.20.1, NumPy 2.4.6 e Pillow 13.0.0 em um ambiente separado. O preparador usa os pesos oficiais, verifica os hashes e grava os artefatos em `dados/modelos/stable-signature`.

```bash
uv venv --python 3.12 dados/conversor
```

```bash
uv pip install --python dados/conversor/bin/python --index https://download.pytorch.org/whl/cpu "torch==2.10.0+cpu" "onnx==1.20.1" "numpy==2.4.6" "pillow==13.0.0"
```

```bash
dados/conversor/bin/python -m bateria.preparar_assinatura
```

Ajuste os caminhos de prova e desenvolvimento ao seu ambiente. Para repetir os três grupos históricos com o código atual, use a semente e a lista abaixo. Para obter cargas diferentes, omita `--semente`. O Stable Signature mantém a chave fixa do decodificador público.

```bash
.venv/bin/python -m bateria.prova dados/prova --desenvolvimento dados/mix --semente b9e0c2dc243e06b846a355fa286ec7db --familias dwt_novo stable_signature rivagan
```

Cada rodada cria um diretório exclusivo com protocolo, versões, hashes, PNGs, leituras, SSIM e LPIPS. O código de retorno informa se houve falhas experimentais ou uma família sem pares válidos. Consulte `resumo.json` para avaliar a eficácia. A execução de desenvolvimento é separada.

```bash
.venv/bin/python bateria/rodar.py dados/mix
```

O ensaio não inclui marcas proprietárias de outros serviços. Uma saída que passe por estes testes ainda pode conter outros sinais.
