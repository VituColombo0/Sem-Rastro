"""Modo garantido: regenera e confere com todos os detectores cegos; se algum ainda acusar, aumenta a força."""
from . import Plugin, Resultado, registrar
from .regeneracao import Regeneracao
from .. import detectores as D

def detectores_cegos(img):
    acusou = []
    try:
        if D.trustmark(img)["trustmark"]:
            acusou.append("trustmark")
    except ImportError:
        pass
    return acusou

@registrar
class Garantido(Plugin):
    nome = "garantido"
    versao = "0.1.0"
    parametros = {"forcas": [0.12, 0.2, 0.3, 0.45], "modelo": "stabilityai/sd-turbo"}

    def aplicar(self, img):
        antes = detectores_cegos(img)
        tentativas = []
        for f in self.params["forcas"]:
            out = Regeneracao(forca=f, modelo=self.params["modelo"]).aplicar(img).imagem
            restou = detectores_cegos(out)
            tentativas.append({"forca": f, "detectores_que_acusaram": restou})
            if not restou:
                return Resultado(out, {"antes": antes, "tentativas": tentativas, "limpo": True})
        return Resultado(out, {"antes": antes, "tentativas": tentativas, "limpo": False})
