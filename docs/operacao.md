# Operação do Sem-Rastro

## Modos e formatos

O padrão aplica ruído leve com semente 0 e remove os metadados no fim. A etapa `metadados` isolada preserva os pixels da referência, que já inclui a rotação da câmera e a conversão de perfil para sRGB. Com `--completo`, a CLI ativa `cego,metadados`. Os nomes antigos `verificado` e `garantido` são aliases de `cego`.

O programa aceita entradas estáticas JPEG, PNG, WebP, HEIC, HEIF, TIFF, BMP e GIF. Para documentos com várias páginas ou animações, exporte cada quadro separadamente. A CLI aceita até 24 milhões de pixels e lado máximo de 16.384. O processamento visual precisa de dados de oito bits. O modo de metadados também aceita cinza de 16 bits sem perfil ou transparência. O redimensionamento interno da difusão precisa deixar pelo menos oito pixels em cada lado. O canal alfa é preservado. O SSIM considera alfa quando presente e o LPIPS mede RGB.

A entrada e a saída não podem se sobrepor. A gravação exige um sistema de arquivos com suporte a links físicos. O percurso conserva subpastas e extensões de origem, por exemplo, `a/foto.jpg.png` e `b/foto.png`. O programa recusa colisões antes de iniciar o lote. Use `--novo-lote` para processar de novo sem trocar o diretório principal.

## Limites do modo completo

A versão 0.3.8 exige SSIM acima de 0,85 e LPIPS abaixo de 0,10. Os limites são estritos. O campo `guia_vae` registra se o modo cego também usou a reconstrução determinística do autoencoder do SD-Turbo. Os demais modelos cadastrados usam a composição anterior. Em `etapas`, o elemento `cego` registra o `perfil` de composição, o índice da proposta selecionada e as medições em `tentativas`.

Nos perfis com guia, `contraste_luma` registra o desvio padrão da luminância e `textura_luma` mede a variação entre vizinhos. O primeiro perfil reduz `ganho_detalhe` de 0,72 até 0,68 conforme o contraste vai de 56 a 72 níveis. O campo `ganho_tons` indica a intensidade aplicada aos tons. Abaixo de seis níveis de textura, a primeira tentativa redistribui parte de `ganho_cor_fina` para `ganho_cor`. A transição é cúbica entre quatro e seis níveis. Se a proposta falhar nos limites de qualidade, o programa tenta o mesmo perfil sem a redistribuição e depois os demais perfis.

Com o guia VAE, o primeiro perfil aprovado pode receber um refinamento quando o limite de cor é de pelo menos 14 níveis. Para calcular a atenuação de base, o plugin escolhe a maior entre duas reduções da correção. A primeira diminui gradualmente quando o LPIPS passa de 0,055 e chega a zero em 0,06. A segunda tenta ampliar a margem de qualidade quando o SSIM está entre 0,85 e 0,855. Essa segunda opção também vale para LPIPS acima de 0,06. O contraste reduz a atenuação de base gradualmente entre 60 e 72 níveis, até chegar a zero.

Somente no perfil de 22 níveis, o plugin faz uma transição da atenuação de base para 1,6% conforme a textura aumenta de 12 a 16 níveis ou o contraste aumenta de 96 a 112. Prevalece a transição mais avançada. Ela começa quando o SSIM supera 0,855 e o LPIPS supera 0,035. Ganha peso gradualmente até SSIM de 0,860 e LPIPS de 0,040. O resultado continua limitado a 1,8% e exige uma única tentativa de refinamento, sem repetir a difusão.

O campo `atenuacao` registra a fração retirada da correção antes do arredondamento. Por exemplo, `0.004` reduz a correção em 0,4%. O relatório preserva as duas medições em `tentativas`. O índice `indice_selecionado` aponta para a imagem entregue, que pode ser a primeira se o refinamento não melhorar simultaneamente SSIM e LPIPS. O programa executa os detectores depois de gravar o PNG em memória.

O campo `peso` é nulo na composição multiescala e só se aplica à interpolação uniforme. Consulte o [protocolo de avaliação](avaliacao.md) para a comparação com a versão anterior.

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

A CLI retorna 0 para lote concluído, inclusive os processados sem confirmação, 1 para erros por arquivo, 2 para entrada, destino, lote vazio ou falha de relatório e 3 para pendências de verificação ou qualidade. O resumo discrimina as saídas sem confirmação.

## API e modelos

O campo `modelo` do formulário e a opção `--modelo` aceitam somente modelos cadastrados. A variável de ambiente `SEMRASTRO_MODELOS` recebe um objeto JSON que mapeia nomes no formato `organização/modelo` para revisões Git de 40 caracteres hexadecimais. O padrão SD-Turbo tem revisão fixa. A compatibilidade de outros modelos com img2img, pesos Safetensors e VAE precisa ser validada pelo administrador. O servidor não aceita caminhos arbitrários de clientes.

A API devolve `relatorio` e `imagem_png_base64`. Respostas 4xx sinalizam erros de entrada, autenticação, limites ou fila cheia. Uma leitura inconclusiva gera 503 sem imagem. O envio é local por padrão. Para acesso compartilhado, defina `SEMRASTRO_TOKEN`, use o esquema Bearer no cabeçalho de autorização e proteja a conexão no proxy de entrada. Não grave credenciais no repositório.

Use um processo por GPU. Cada processo recebe até três trabalhos, executa um por vez e aplica cota de 30 uploads autenticados por minuto. São aceitos 12 MiB de arquivo com até 64 KiB de envelope, oito milhões de pixels e um quadro. O envio tem prazo de 15 segundos e a espera pela tarefa de 90 segundos. Após expirar, uma rotina nativa em curso ainda pode terminar e mantém sua vaga até lá.

## Referências anteriores

Os exemplos de [C2PA](https://c2pa.org/public-testfiles) e as imagens rotuladas do [conjunto de referência](https://huggingface.co/datasets/julienlucas/midjourney-dalle-sd-nanobananapro-dataset) são entradas externas. O script `bateria/arquivos_reais.py` mede manifestos e transições do classificador. O limiar de classificação é superior a 0,5. Os resultados históricos da versão 0.2.1, incluindo 20 de 20 amostras conhecidas, não são uma estimativa de generalização. Veja o [protocolo independente](avaliacao.md).
