"""Composição multiescala entre uma entrada RGB e a respectiva reconstrução."""

from functools import partial

import numpy as np
from PIL import Image, ImageChops
from skimage.filters import gaussian

# Limite de correção de cor (níveis de 8 bits), detalhe e tons intermediários.
# Diminua primeiro o detalhe reconstruído para preservar texturas da entrada.
_PERFIS = (
    (21, 0.48, 1.0),
    (16, 0.34, 1.0),
    (12, 0.22, 1.0),
    (9, 0.13, 1.0),
    (7, 0.09, 0.76),
    (5, 0.05, 0.55),
    (3, 0.04, 0.30),
    (2, 0.01, 0.10),
)


def _suavizar(x, sigma):
    return gaussian(x, sigma, channel_axis=-1, preserve_range=True, mode="mirror")


def _bandas(delta):
    # Luminância em RGB codificado. As diferenças em ponto flutuante são
    # assinadas, sem quantização nem estouro nas regiões próximas de preto.
    lum = _luma(delta)
    cor = delta - lum
    detalhe = lum - _suavizar(lum, 1.5)
    tons = _suavizar(lum, 2.5) - 0.8 * _suavizar(lum, 10)
    tons = 1.45 * np.clip(tons, -6, 6)
    # Atenua desvios amplos de cor e transfere o detalhe cromático regenerado.
    cor = cor + 1.75 * (cor - _suavizar(cor, 0.7)) - 0.28 * _suavizar(cor, 5)
    return cor, detalhe, tons


def _aplicar(entrada, original, ajuste, atenuacao=0.0, *, luma=None, atenuacao_luma=0.0):
    # Atenue o resíduo contínuo antes de arredondar ou redimensionar.
    if atenuacao_luma:
        ajuste = ajuste - atenuacao_luma * luma
    if atenuacao:
        ajuste = ajuste - atenuacao * ajuste
    if entrada.size == (ajuste.shape[1], ajuste.shape[0]):
        return Image.fromarray(np.rint(original + ajuste).clip(0, 255).astype(np.uint8))
    # Para entradas grandes, ampliar apenas a correção, sem reamostrar a foto.
    mapa = Image.fromarray(np.rint(ajuste + 128).clip(0, 255).astype(np.uint8))
    mapa = mapa.resize(entrada.size, Image.Resampling.BILINEAR)
    return ImageChops.add(entrada, mapa, offset=-128)


# Limite RGB, ganho de detalhe, ganho de tons, cor, detalhe de cor e
# compensação da deriva cromática. Os últimos perfis priorizam áreas lisas.
_PERFIS_COM_GUIA = (
    (22, 0.72, 0.85, 1.00, 1.90, 0.32),
    (18, 0.57, 1.00, 1.02, 1.96, 0.36),
    (14, 0.36, 1.00, 0.95, 2.00, 0.40),
    (11, 0.27, 0.98, 1.10, 2.00, 0.40),
    (9, 0.15, 0.70, 1.10, 1.90, 0.50),
    (8, 0.10, 0.49, 1.30, 1.50, 0.60),
    (7, 0.08, 0.43, 1.34, 1.50, 0.62),
    (5, 0.04, 0.30, 1.30, 1.50, 0.60),
    (3, 0.02, 0.20, 1.20, 1.50, 0.60),
    (1, 0.01, 0.07, 1.00, 1.00, 0.50),
)

_ESCALA, _TETO, _GANHO = 3.05, 8.75, 1.55


def _luma(d):
    return d[..., :1] * 0.299 + d[..., 1:2] * 0.587 + d[..., 2:] * 0.114


def _bandas_guiadas(delta, referencia):
    # A difusão fornece a variação de tons. Os detalhes vêm da passagem
    # determinística pelo VAE, que dispensa a injeção de ruído no latente.
    luma = _luma(delta)
    luz_guia = _luma(referencia)
    tons = _suavizar(luma, _ESCALA) - 0.8 * _suavizar(luma, 4 * _ESCALA)
    tons = _TETO * np.tanh(tons * (_GANHO / _TETO))
    detalhe = luz_guia - _suavizar(luz_guia, 1.6)
    cor = ((delta - luma) + (referencia - luz_guia)) * 0.5
    return tons, detalhe, cor, cor - _suavizar(cor, 0.7), _suavizar(cor, 4)


def _textura(luma):
    """Valor RMS das diferenças entre vizinhos, com o mesmo peso por eixo."""
    energias = []
    for eixo in (0, 1):
        if luma.shape[eixo] > 1:
            diferenca = np.diff(luma, axis=eixo)
            energias.append(np.mean(diferenca * diferenca))
    return float(np.sqrt(np.mean(energias))) if energias else 0.0


def transicao_detalhe(contraste):
    """Fração da redução de detalhe para bordas de alto contraste."""
    return min(1.0, max(0.0, (contraste - 56) / 16))


def _perfis_guiados(contraste, textura):
    # Em cenas com alto contraste, transfira menos detalhe do guia para
    # preservar as bordas da entrada. A cor ainda depende da textura local.
    transicao_tons = min(1.0, max(0.0, (contraste - 16) / 8))
    # Interpolação cúbica com derivada nula nos dois extremos. Assim,
    # pequenas variações perto dos limiares afetam menos a correção de cor.
    t = min(1.0, max(0.0, (6 - textura) / 2))
    parcela = 0.10 * t * t * (3 - 2 * t)
    limite, alto, medio, cromatico, fino, amplo = _PERFIS_COM_GUIA[0]
    medio = 1.0 - (1.0 - medio) * transicao_tons
    alto -= 0.04 * transicao_detalhe(contraste)
    if parcela > 0:
        # Reforce a cor suave sem aumentar a soma dos ganhos de cor.
        yield limite, alto, medio, cromatico + parcela, fino - parcela, amplo
    # Mantenha a primeira opção anterior caso a nova exceda as metas.
    yield limite, alto, medio, cromatico, fino, amplo
    yield from _PERFIS_COM_GUIA[1:]


def _guiadas(entrada, original, delta, guia):
    tamanho = (original.shape[1], original.shape[0])
    if guia.size != tamanho:
        guia = guia.resize(tamanho, Image.Resampling.LANCZOS)
    referencia = np.asarray(guia, dtype=np.float32) - original
    tons, detalhe, cor, alta, baixa = _bandas_guiadas(delta, referencia)
    luma = _luma(original)
    contraste = float(luma.std())
    textura = _textura(luma)

    def compor(limite, alto, medio, cromatico, fino, amplo, sigma_cor=4):
        fundo = baixa if sigma_cor == 4 else _suavizar(cor, sigma_cor)
        ajuste_cor = cor * cromatico + alta * fino - fundo * amplo
        bordas = detalhe * alto
        meios = tons * medio
        ajuste = np.clip(ajuste_cor, -limite, limite) + bordas + meios
        return (
            partial(_aplicar, entrada, original, ajuste, luma=bordas + meios),
            {
                "metodo": "multiescala_vae",
                "contraste_luma": contraste,
                "textura_luma": textura,
                "limite_cor": limite,
                "ganho_detalhe": alto,
                "ganho_tons": medio,
                "ganho_cor": cromatico,
                "ganho_cor_fina": fino,
                "compensacao_cor": amplo,
                "sigma_cor": sigma_cor,
                "tamanho_trabalho": list(tamanho),
            },
        )

    for perfil in _perfis_guiados(contraste, textura):
        yield compor(*perfil)
        if perfil[0] == 7:
            # Antes dos perfis mais fracos, preserve a cor de fundo com
            # uma referência mais local. Calcule a banda só se necessário.
            yield compor(8, 0.06, 0.40, 1.50, 1.75, 1.20, sigma_cor=2.5)


def composicoes(entrada, regenerada, guia=None):
    """Cada função reaplica o mesmo resíduo sem repetir a difusão ou as bandas."""
    if entrada.size != regenerada.size or entrada.mode != "RGB" or regenerada.mode != "RGB":
        raise ValueError("A composição exige duas imagens RGB das mesmas dimensões")
    if guia is not None and (guia.size != entrada.size or guia.mode != "RGB"):
        raise ValueError("O guia precisa ter o modo RGB e as dimensões da entrada")
    ref = entrada
    if max(entrada.size) > 1024:
        ref = entrada.copy()
        ref.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        regenerada = regenerada.resize(ref.size, Image.Resampling.LANCZOS)
    original = np.asarray(ref, dtype=np.float32)
    delta = np.asarray(regenerada, dtype=np.float32) - original
    if not np.ptp(delta, axis=(0, 1)).any():
        # Um deslocamento uniforme não tem detalhes para decompor.
        for peso in (1.0, 0.8, 0.65, 0.45, 0.30, 0.15, 0.05, 0.01):
            yield (
                partial(_aplicar, entrada, original, peso * delta),
                {
                    "metodo": "uniforme",
                    "peso": peso,
                },
            )
        return

    if guia is not None:
        yield from _guiadas(entrada, original, delta, guia)
        return
    cor, detalhe, tons = _bandas(delta)
    for limite, alto, medio in _PERFIS:
        ajuste = np.clip(cor, -limite, limite) + medio * tons + alto * detalhe
        yield (
            partial(_aplicar, entrada, original, ajuste),
            {
                "metodo": "multiescala",
                "limite_cor": limite,
                "ganho_detalhe": alto,
                "ganho_tons": medio,
                "tamanho_trabalho": list(ref.size),
            },
        )


def propostas(entrada, regenerada, guia=None):
    """Gera as imagens de cada perfil antes do refinamento por qualidade."""
    for compor, perfil in composicoes(entrada, regenerada, guia):
        yield compor(), perfil
