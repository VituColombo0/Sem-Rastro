"""Dessincronização geométrica imperceptível: microrrotação, zoom e deslocamento.

Marcas lidas por correlação dependem do alinhamento exato dos pixels. Uma
rotação abaixo de um grau com zoom de 2 a 3% (recortado de volta ao tamanho
original) desalinha a leitura sem mudar o que se vê. Os valores são sorteados
a partir do conteúdo da própria imagem, então a mesma entrada gera a mesma
saída, mas quem só tem a saída não sabe qual transformação desfazer. O
relatório não registra os valores sorteados pelo mesmo motivo.
"""

import math
from hashlib import sha256
from typing import ClassVar

import numpy as np
from PIL import Image

from . import Plugin, Resultado, registrar


@registrar
class Dessincronizar(Plugin):
    nome = "dessincronizar"
    versao = "1.0.0"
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
        # Matriz inversa (saída -> entrada) em torno do centro, num único reamostramento.
        t = math.radians(angulo)
        cos, sen = math.cos(t) / zoom, math.sin(t) / zoom
        cx, cy = w / 2, h / 2
        a, b, d, e = cos, sen, -sen, cos
        c = cx - a * cx - b * cy + dx
        f = cy - d * cx - e * cy + dy
        modo = img.mode
        base = img if modo in ("RGB", "RGBA", "L", "LA") else img.convert("RGBA")
        saida = base.transform((w, h), Image.AFFINE, (a, b, c, d, e, f), resample=Image.BICUBIC)
        if saida.mode != modo and modo not in ("RGB", "RGBA", "L", "LA"):
            saida = saida.convert(modo)
        return Resultado(
            saida,
            {
                "aplicada": True,
                "faixa_angulo_graus": [self.params["angulo_min"], self.params["angulo_max"]],
                "faixa_zoom": [self.params["zoom_min"], self.params["zoom_max"]],
                "valores_registrados": False,
            },
        )
