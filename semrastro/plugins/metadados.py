"""Remove EXIF, XMP, C2PA, ICC e blocos de texto PNG copiando só os pixels."""
from PIL import Image, ImageOps
from . import Plugin, Resultado, registrar

@registrar
class Metadados(Plugin):
    nome = "metadados"
    versao = "0.1.0"

    def aplicar(self, img):
        removidos = sorted(k for k in img.info if k not in ("dpi",))
        img = ImageOps.exif_transpose(img)  # aplica a rotação da câmera antes de apagar o EXIF
        modo = "RGBA" if img.mode in ("RGBA", "LA", "P") and "transparency" in img.info or img.mode == "RGBA" else "RGB"
        limpa = Image.new(modo, img.size)
        limpa.putdata(list(img.convert(modo).getdata()))
        return Resultado(limpa, {"removidos": removidos, "exif": bool(img.getexif())})
