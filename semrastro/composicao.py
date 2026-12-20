"""Composição multiescala entre uma entrada RGB e a respectiva reconstrução."""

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
    lum = delta[..., :1] * 0.299 + delta[..., 1:2] * 0.587 + delta[..., 2:] * 0.114
    cor = delta - lum
    detalhe = lum - _suavizar(lum, 1.5)
    tons = _suavizar(lum, 2.5) - 0.8 * _suavizar(lum, 10)
    tons = 1.45 * np.clip(tons, -6, 6)
    # Atenua desvios amplos de cor e transfere o detalhe cromático regenerado.
    cor = cor + 1.75 * (cor - _suavizar(cor, 0.7)) - 0.28 * _suavizar(cor, 5)
    return cor, detalhe, tons


def _aplicar(entrada, original, ajuste):
    if entrada.size == (ajuste.shape[1], ajuste.shape[0]):
        return Image.fromarray(np.rint(original + ajuste).clip(0, 255).astype(np.uint8))
    # Para entradas grandes, ampliar apenas a correção, sem reamostrar a foto.
    mapa = Image.fromarray(np.rint(ajuste + 128).clip(0, 255).astype(np.uint8))
    mapa = mapa.resize(entrada.size, Image.Resampling.BILINEAR)
    return ImageChops.add(entrada, mapa, offset=-128)


def propostas(entrada, regenerada):
    """Gera alternativas em ordem fixa. Não recebe leitores ou mensagens."""
    if entrada.size != regenerada.size or entrada.mode != "RGB" or regenerada.mode != "RGB":
        raise ValueError("A composição exige duas imagens RGB das mesmas dimensões")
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
            yield _aplicar(entrada, original, peso * delta), {"metodo": "uniforme", "peso": peso}
        return

    cor, detalhe, tons = _bandas(delta)
    for limite, alto, medio in _PERFIS:
        ajuste = np.clip(cor, -limite, limite) + medio * tons + alto * detalhe
        yield (
            _aplicar(entrada, original, ajuste),
            {
                "metodo": "multiescala",
                "limite_cor": limite,
                "ganho_detalhe": alto,
                "ganho_tons": medio,
                "tamanho_trabalho": list(ref.size),
            },
        )
