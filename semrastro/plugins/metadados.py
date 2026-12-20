"""Cria um novo contêiner só com as bandas da referência normalizada."""

from PIL import Image

from . import Plugin, Resultado, registrar


@registrar
class Metadados(Plugin):
    nome = "metadados"

    def aplicar(self, img):
        if img.mode not in ("RGB", "RGBA", "L", "LA", "I;16"):
            raise ValueError("Normalize o modo antes de remover os metadados")
        limpa = Image.new(img.mode, img.size)
        limpa.paste(img)
        return Resultado(limpa, {"removidos": sorted(img.info), "exif": bool(img.getexif())})
