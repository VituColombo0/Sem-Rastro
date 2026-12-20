"""Transformação cega. O plugin não recebe identificadores ou leituras de marcas."""

from typing import ClassVar

from PIL import Image

from ..detectores import qualidade
from ..percepcao import META_LPIPS, META_SSIM, lpips
from . import Plugin, Resultado, registrar
from .regeneracao import Regeneracao


@registrar
class Cego(Plugin):
    nome = "cego"
    versao = "0.3.0"
    requer = (*Regeneracao.requer, "torchvision", "torchmetrics")
    parametros: ClassVar[dict] = {
        "modelo": Regeneracao.parametros["modelo"],
        "forca": 0.12,
        "semente": 0,
        "ssim_minimo": META_SSIM,
        "lpips_maximo": META_LPIPS,
    }
    limites: ClassVar[dict] = {"ssim_minimo": (0, 1), "lpips_maximo": (0, 1)}

    def __init__(self, **params):
        super().__init__(**params)
        self.regenerador = Regeneracao(
            **{k: self.params[k] for k in ("modelo", "forca", "semente")}
        )

    def aplicar(self, img):
        # Uma inferência. A composição usa exclusivamente a referência marcada e
        # sua reconstrução, sem qualquer consulta a detectores ou ao arquivo-fonte.
        rgb = img.convert("RGB")
        etapa = self.regenerador.aplicar(rgb)
        reconstruida = etapa.imagem.convert("RGB")
        tentativas = []
        for peso in (1.0, 0.80, 0.65, 0.45, 0.30):
            proposta = reconstruida.copy() if peso == 1.0 else Image.blend(rgb, reconstruida, peso)
            if "A" in img.getbands():
                proposta.putalpha(img.getchannel("A"))
            q = qualidade(img, proposta)
            distancia = lpips(img, proposta)
            aprovada = (
                not q["pixels_identicos"]
                and q["ssim"] is not None
                and q["ssim"] > self.params["ssim_minimo"]
                and distancia <= self.params["lpips_maximo"]
            )
            tentativas.append(
                {"peso": peso, "ssim": q["ssim"], "lpips": distancia, "atingiu_meta": aprovada}
            )
            if aprovada or q["pixels_identicos"]:
                break
        # Sem devolução silenciosa do original caso a meta de qualidade falhe.
        return Resultado(
            proposta,
            {
                "regeneracao": etapa.relatorio,
                "tentativas": tentativas,
                "peso": peso,
                "parametros": self.params,
            },
        )


Verificado = Garantido = Cego
