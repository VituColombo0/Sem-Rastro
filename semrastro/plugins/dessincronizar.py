"""Dessincronização geométrica imperceptível: microrrotação, zoom e deslocamento.

Marcas lidas por correlação dependem do alinhamento exato dos pixels. Uma
rotação abaixo de um grau com zoom de 2 a 3% (recortado de volta ao tamanho
original) desalinha a leitura sem mudar o que se vê. Os valores são sorteados
a partir do conteúdo da própria imagem, então a mesma entrada gera a mesma
saída, mas quem só tem a saída não sabe qual transformação desfazer. O
relatório não registra os valores sorteados pelo mesmo motivo.

O zoom sorteado é só um piso. Em imagens largas ou altas a rotação expõe os
cantos, então o zoom sobe até a janela girada caber inteira na entrada, e o
relatório conta os pixels de preenchimento que sobrarem (o esperado é zero).
"""

import math
from hashlib import sha256
from typing import ClassVar

import numpy as np
from PIL import Image

from . import Plugin, Resultado, registrar

MARGEM = 1.0  # folga, em pixels, para o filtro bicúbico não ler fora da entrada
ZOOM_TETO = 1.2  # acima disso o ângulo diminui em vez de o zoom crescer


def zoom_minimo(w, h, angulo, dx, dy):
    """Menor zoom com que a saída girada e deslocada fica dentro da entrada.

    Cada canto da saída volta para a entrada em (w/2·cos θ + h/2·sen θ)/zoom + |dx|
    na horizontal (e o simétrico na vertical). Exigir que isso caiba em w/2, com a
    margem do filtro, dá zoom ≥ (w·cos θ + h·sen θ)/(w − 2·(|dx| + margem)). Em
    proporção 1:1 fica perto de cos θ + sen θ; em geral cresce com max(w/h, h/w).
    """
    t = abs(math.radians(angulo))
    cos, sen = math.cos(t), math.sin(t)
    zx = (w * cos + h * sen) / (w - 2 * (abs(dx) + MARGEM))
    zy = (h * cos + w * sen) / (h - 2 * (abs(dy) + MARGEM))
    return max(zx, zy)


def angulo_maximo(w, h, dx, dy):
    """Maior ângulo, em graus, que cabe em ZOOM_TETO (usa cos θ = 1, a favor da cobertura)."""
    largura, altura = w - 2 * (abs(dx) + MARGEM), h - 2 * (abs(dy) + MARGEM)
    sen = min((ZOOM_TETO * largura - w) / h, (ZOOM_TETO * altura - h) / w)
    return math.degrees(math.asin(min(1.0, max(0.0, sen))))


@registrar
class Dessincronizar(Plugin):
    nome = "dessincronizar"
    versao = "1.1.0"
    parametros: ClassVar[dict] = {
        "angulo_min": 0.5,
        "angulo_max": 0.8,
        "zoom_min": 1.02,
        "zoom_max": 1.03,
        "deslocamento_max": 1.5,
        "semente": None,
    }
    limites: ClassVar[dict] = {
        "angulo_min": (0, 5),
        "angulo_max": (0, 5),
        "zoom_min": (1, 1.2),
        "zoom_max": (1, 1.2),
        "deslocamento_max": (0, 20),
        "semente": (0, 2**63 - 1),
    }

    def _sorteio(self, img):
        p = self.params
        semente = p["semente"]
        if semente is None:
            semente = int.from_bytes(sha256(img.tobytes()).digest()[:8], "big")
        rng = np.random.default_rng(semente)
        angulo = rng.uniform(p["angulo_min"], p["angulo_max"]) * rng.choice([-1, 1])
        zoom = rng.uniform(p["zoom_min"], p["zoom_max"])
        dx, dy = rng.uniform(-p["deslocamento_max"], p["deslocamento_max"], 2)
        return angulo, zoom, dx, dy

    def aplicar(self, img):
        w, h = img.size
        if min(w, h) < 64:
            return Resultado(img, {"aplicada": False, "motivo": "imagem_pequena"})
        angulo, zoom, dx, dy = self._sorteio(img)
        ajustada = False
        if zoom_minimo(w, h, angulo, dx, dy) > ZOOM_TETO:
            # Proporções extremas (faixas, panorâmicas longas): limite o ângulo.
            angulo = math.copysign(min(abs(angulo), angulo_maximo(w, h, dx, dy)), angulo)
            ajustada = True
        piso = zoom_minimo(w, h, angulo, dx, dy)
        if zoom < piso:
            zoom, ajustada = piso, True
        # Matriz inversa (saída -> entrada) em torno do centro, num único reamostramento.
        t = math.radians(angulo)
        cos, sen = math.cos(t) / zoom, math.sin(t) / zoom
        cx, cy = w / 2, h / 2
        a, b, d, e = cos, sen, -sen, cos
        c = cx - a * cx - b * cy + dx
        f = cy - d * cx - e * cy + dy
        modo = img.mode
        base = img if modo in ("RGB", "RGBA", "L", "LA") else img.convert("RGBA")
        matriz = (a, b, c, d, e, f)
        saida = base.transform((w, h), Image.AFFINE, matriz, resample=Image.BICUBIC)
        # A mesma transformação sobre uma máscara cheia mostra onde o Pillow preencheu.
        mascara = Image.new("L", (w, h), 255).transform(
            (w, h), Image.AFFINE, matriz, resample=Image.BICUBIC
        )
        preenchidos = int(np.count_nonzero(np.asarray(mascara) < 255))
        if saida.mode != modo and modo not in ("RGB", "RGBA", "L", "LA"):
            saida = saida.convert(modo)
        return Resultado(
            saida,
            {
                "aplicada": True,
                "faixa_angulo_graus": [self.params["angulo_min"], self.params["angulo_max"]],
                "faixa_zoom": [self.params["zoom_min"], self.params["zoom_max"]],
                "valores_registrados": False,
                "cobertura_ajustada": ajustada,
                "pixels_preenchidos": preenchidos,
            },
        )
