# Prova independente e fidelidade visual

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

### Como repetir a prova mais recente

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
