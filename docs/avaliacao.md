# Prova independente e fidelidade visual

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

Ajuste os caminhos de prova e desenvolvimento ao seu ambiente. Para repetir a rodada registrada, use a semente abaixo. Para obter cargas diferentes, omita `--semente`. O Stable Signature mantém a chave fixa do decodificador público.

```bash
.venv/bin/python -m bateria.prova dados/prova --desenvolvimento dados/mix --semente b9e0c2dc243e06b846a355fa286ec7db
```

Cada rodada cria um diretório exclusivo com protocolo, versões, hashes, PNGs, leituras, SSIM e LPIPS. O código de retorno informa se houve falhas experimentais ou uma família sem pares válidos. Consulte `resumo.json` para avaliar a eficácia. A execução de desenvolvimento é separada.

```bash
.venv/bin/python bateria/rodar.py dados/mix
```

O ensaio não inclui marcas proprietárias de outros serviços. Uma saída que passe por estes testes ainda pode conter outros sinais.
