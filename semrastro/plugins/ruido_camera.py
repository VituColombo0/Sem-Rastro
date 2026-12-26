"""Perturbação leve: ruído de sensor, microrredimensionamento e recompressão JPEG.

Sem semente explícita, o ruído vem da entropia do sistema a cada chamada. Uma
semente fixa geraria o mesmo campo de ruído em toda imagem do mesmo tamanho, e
quem tem o código poderia correlacioná-lo com a saída para saber que ela passou
por aqui. O relatório só registra a semente quando ela foi informada.
"""

import io
from typing import ClassVar

import numpy as np
from PIL import Image

from . import Plugin, Resultado, registrar


@registrar
class RuidoCamera(Plugin):
    nome = "ruido_camera"
    limites: ClassVar[dict] = {
        "sigma": (0, 100),
        "escala": (0.01, 1),
        "qualidade_jpeg": (1, 100),
        "semente": (0, 2**63 - 1),
    }
    parametros: ClassVar[dict] = {
        "sigma": 2.0,
        "escala": 0.97,
        "qualidade_jpeg": 90,
        "semente": None,
    }

    def aplicar(self, img):
        p = self.params
        # default_rng(None) sorteia a semente da entropia do sistema, sem guardá-la.
        rng = np.random.default_rng(p["semente"])
        w, h = img.size
        # Cinza continua cinza: converter para RGB triplicaria o PNG sem ganho.
        modo = "L" if img.mode in ("L", "LA") else "RGB"
        forma = (h, w) if modo == "L" else (h, w, 3)
        x = (
            img.convert(modo)
            .resize((max(1, int(w * p["escala"])), max(1, int(h * p["escala"]))), Image.LANCZOS)
            .resize((w, h), Image.LANCZOS)
        )
        a = (
            np.asarray(x, dtype=np.float32)
            + rng.standard_normal(forma, dtype=np.float32) * p["sigma"]
        )
        x = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        buf = io.BytesIO()
        x.save(buf, "JPEG", quality=p["qualidade_jpeg"])
        buf.seek(0)
        with Image.open(buf) as jpeg:
            return Resultado(jpeg.convert(modo), dict(p))
