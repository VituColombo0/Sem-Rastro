"""Correção final do resíduo RGB, sem consultar leitores de marcas."""

from dataclasses import dataclass

import numpy as np
from PIL import Image

from .composicao import _luma, _suavizar


@dataclass(frozen=True)
class Ajuste:
    """Percentuais aplicados à diferença entre o PNG proposto e a entrada."""

    luma: int = 0
    cor: int = 0
    sigma_luma: int = 0
    sigma_cor: int = 0


def aplicar_ajuste(entrada, proposta, ajuste):
    """Combine as bandas em ponto flutuante e quantize apenas o resultado."""
    y = np.asarray(proposta.convert("RGB"), dtype=np.float32)
    delta = y - np.asarray(entrada.convert("RGB"), dtype=np.float32)
    if ajuste.luma == ajuste.cor and not (ajuste.sigma_luma or ajuste.sigma_cor):
        combinado = y + delta * (ajuste.luma / 100)
    else:
        luz = _luma(delta)
        cor = delta - luz
        if ajuste.sigma_luma:
            luz = luz - _suavizar(luz, ajuste.sigma_luma)
        if ajuste.sigma_cor:
            cor = _suavizar(cor, ajuste.sigma_cor)
        luz *= ajuste.luma / 100
        cor *= ajuste.cor / 100
        # Some primeiro a banda filtrada. Mudar a ordem da soma em
        # float32 pode mudar o arredondamento final de meio nível RGB.
        combinado = y + luz + cor if ajuste.sigma_luma else y + cor + luz
    return Image.fromarray(np.rint(combinado).clip(0, 255).astype(np.uint8))


def _contraste_baixo(textura, contraste, limite, ssim, lpips):
    if limite < 22:
        if lpips >= 0.09:
            return Ajuste(cor=-4)
        if limite >= 18:
            return None
        if lpips < 0.05:
            return Ajuste(luma=-6)
        return Ajuste(luma=-25, cor=25, sigma_cor=2) if ssim < 0.87 else None

    if ssim < 0.89:
        if lpips < 0.05:
            return None
        if textura < 6:
            return Ajuste(luma=-25, cor=25, sigma_cor=4)
        return Ajuste(luma=-6) if textura >= 12 and lpips < 0.06 else None

    if lpips >= 0.07:
        return Ajuste(luma=-3, cor=-3)
    if textura < 6:
        fator = -8 if contraste < 30 else -4
        return Ajuste(luma=fator, cor=fator)
    return Ajuste(luma=-3) if ssim >= 0.92 else None


def _distancia_baixa(textura, contraste, ssim, lpips):
    if textura < 8:
        return Ajuste(luma=-25, cor=10) if ssim < 0.87 else Ajuste(luma=-3)
    if textura < 10:
        if ssim < 0.89:
            return None
        return Ajuste(luma=-4 if lpips < 0.04 else -10)

    if lpips < 0.04:
        return Ajuste(luma=-3) if ssim < 0.87 else None
    if contraste < 55:
        return Ajuste(luma=-4) if ssim < 0.90 else None
    return Ajuste(luma=-20, cor=10, sigma_luma=1) if lpips < 0.05 else None


def escolher(perfil, ssim, lpips):
    """Use a mesma calibração de cena nas duas plataformas. Veja docs/avaliacao.md."""
    textura = perfil["textura_luma"]
    contraste = perfil["contraste_luma"]
    limite = perfil["limite_cor"]
    if contraste < 45:
        return _contraste_baixo(textura, contraste, limite, ssim, lpips)
    if lpips < 0.07:
        return _distancia_baixa(textura, contraste, ssim, lpips)
    if ssim < 0.87:
        return Ajuste(luma=-4) if lpips >= 0.08 else None
    if limite >= 18:
        return None
    if textura < 16:
        return Ajuste(cor=-50, sigma_cor=4)
    return Ajuste(luma=-3)
