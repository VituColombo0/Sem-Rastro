"""Marca de espalhamento espectral na DCT da luminância (estilo Cox et al.).

Família própria da prova, escrita depois de congelado o modo cego (0.3.12). Ela
orientou a escolha da dessincronização na 0.4.0, então não mede mais uma marca
desconhecida. Cada bit é espalhado em muitos coeficientes de frequência média
por uma sequência pseudoaleatória de chave fixa; a leitura é cega, por
correlação com a mesma sequência.
"""

import cv2
import numpy as np

CHAVE = 20261222
BANDA = (0.03, 0.50)
ALFA = 5.0
BITS = 32


def _y(img):
    ycc = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2YCrCb).astype(np.float32)
    h, w = (ycc.shape[0] // 2) * 2, (ycc.shape[1] // 2) * 2
    return ycc, h, w


def _indices(h, w, nbits):
    u, v = np.meshgrid(np.arange(h) / h, np.arange(w) / w, indexing="ij")
    r = u + v
    idx = np.flatnonzero((r >= BANDA[0]) & (r <= BANDA[1]))
    rng = np.random.default_rng(CHAVE)
    rng.shuffle(idx)
    por_bit = len(idx) // nbits
    if por_bit < 64:
        raise ValueError("Imagem pequena demais para a marca espectral")
    grupos = idx[: por_bit * nbits].reshape(nbits, por_bit)
    chips = rng.choice(np.array([-1.0, 1.0], np.float32), size=grupos.shape)
    return grupos, chips


def marcar(img, bits):
    from PIL import Image

    bits = np.asarray(bits)
    ycc, h, w = _y(img)
    coef = cv2.dct(ycc[:h, :w, 0])
    grupos, chips = _indices(h, w, len(bits))
    sinais = np.where(bits[:, None] == 1, 1.0, -1.0).astype(np.float32)
    plano = coef.reshape(-1)
    plano[grupos] += ALFA * sinais * chips
    ycc[:h, :w, 0] = cv2.idct(plano.reshape(h, w))
    rgb = cv2.cvtColor(np.clip(np.rint(ycc), 0, 255).astype(np.uint8), cv2.COLOR_YCrCb2RGB)
    return Image.fromarray(rgb)


def ler(img, nbits):
    ycc, h, w = _y(img)
    coef = cv2.dct(ycc[:h, :w, 0])
    # Branqueamento: divide pela magnitude local para reduzir a interferência da própria imagem.
    coef = (coef / (cv2.GaussianBlur(np.abs(coef), (0, 0), 4) + 1e-3)).reshape(-1)
    grupos, chips = _indices(h, w, nbits)
    return (np.sum(coef[grupos] * chips, axis=1) > 0).astype(np.uint8)
