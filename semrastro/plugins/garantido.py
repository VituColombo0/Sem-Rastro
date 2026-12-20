"""Transformação cega. O plugin não recebe identificadores ou leituras de marcas."""

from typing import ClassVar

from ..composicao import propostas
from ..detectores import qualidade
from ..percepcao import META_LPIPS, META_SSIM, atende_metas, lpips
from . import Plugin, Resultado, registrar
from .regeneracao import Regeneracao


@registrar
class Cego(Plugin):
    nome = "cego"
    versao = "0.3.1"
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
        selecionada = None
        for proposta, perfil in propostas(rgb, reconstruida):
            if "A" in img.getbands():
                proposta.putalpha(img.getchannel("A"))
            q = qualidade(img, proposta)
            distancia = lpips(img, proposta)
            aprovada = not q["pixels_identicos"] and atende_metas(
                q["ssim"], distancia, self.params["ssim_minimo"], self.params["lpips_maximo"]
            )
            tentativas.append(
                {
                    **perfil,
                    "ssim": q["ssim"],
                    "lpips": distancia,
                    "atingiu_meta": aprovada,
                    "pixels_identicos": q["pixels_identicos"],
                }
            )
            # Se uma atenuação arredondar para a entrada, mantenha a última
            # mudança real e deixe o pipeline sinalizar eventual falha na meta.
            if selecionada is None or not q["pixels_identicos"]:
                selecionada = proposta, perfil, len(tentativas) - 1
            if aprovada or q["pixels_identicos"]:
                break
        imagem, perfil, indice = selecionada
        return Resultado(
            imagem,
            {
                "regeneracao": etapa.relatorio,
                "tentativas": tentativas,
                "indice_selecionado": indice,
                "perfil": perfil,
                "peso": perfil.get("peso"),
                "parametros": self.params,
            },
        )


Verificado = Garantido = Cego
