"""Perturbação leve: ruído de sensor, microrredimensionamento e recompressão JPEG."""
import io
import numpy as np
from PIL import Image
from . import Plugin, Resultado, registrar

@registrar
class RuidoCamera(Plugin):
    nome = "ruido_camera"
    versao = "0.1.0"
    parametros = {"sigma": 2.0, "escala": 0.97, "qualidade_jpeg": 90, "semente": None}

    def aplicar(self, img):
        p = self.params
        rng = np.random.default_rng(p["semente"])
        w, h = img.size
        x = img.convert("RGB").resize((int(w * p["escala"]), int(h * p["escala"])), Image.LANCZOS).resize((w, h), Image.LANCZOS)
        a = np.asarray(x, dtype=np.float32) + rng.normal(0, p["sigma"], (h, w, 3))
        x = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        buf = io.BytesIO(); x.save(buf, "JPEG", quality=p["qualidade_jpeg"]); buf.seek(0)
        return Resultado(Image.open(buf).convert("RGB"), dict(p))
