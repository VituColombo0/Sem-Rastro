"""Regras de entrada comuns à biblioteca, à CLI e à API."""

from io import BytesIO

import numpy as np
import pillow_heif
from PIL import Image, ImageCms, ImageOps

pillow_heif.register_heif_opener()

FORMATOS = ("PNG", "JPEG", "WEBP", "HEIF", "TIFF", "BMP", "GIF")
EXTENSOES = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".gif"}
MAX_PIXELS = 24_000_000
MAX_LADO = 16384


class LimiteImagem(ValueError):
    pass


def validar(img, limite=MAX_PIXELS):
    if min(img.size) < 1 or max(img.size) > MAX_LADO or img.width * img.height > limite:
        raise LimiteImagem(f"Limite de {limite} pixels e {MAX_LADO} por lado")
    if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) != 1:
        raise ValueError("Entradas animadas ou multipágina não são aceitas. Exporte um quadro.")
    if img.mode not in {"I;16", "I;16L", "I;16B"}:
        if (
            img.info.get("bit_depth", 8) > 8
            or any(isinstance(t.args, str) and ";16" in t.args for t in getattr(img, "tile", []))
            or max(getattr(img, "tag_v2", {}).get(258, (8,))) > 8
        ):
            raise ValueError("Profundidade multicanal acima de 8 bits não suportada")


def normalizar(img):
    """Aplica a orientação e estabelece o espaço usado por filtros e métricas."""
    ref = ImageOps.exif_transpose(img)
    if ref.mode in {"I;16", "I;16L", "I;16B"}:
        if "icc_profile" in ref.info or "transparency" in ref.info:
            raise ValueError("Cinza de 16 bits com perfil ou transparência não suportado")
        if ref.mode != "I;16":
            ref = Image.fromarray(np.asarray(ref, dtype=np.uint16))
        return ref
    if ref.mode not in {"RGB", "RGBA", "L", "LA", "P", "1", "CMYK", "YCbCr"}:
        raise ValueError(f"Modo sem conversão fiel para PNG: {ref.mode}")
    if ref.mode == "P" or "transparency" in ref.info:
        ref = ref.convert("RGBA" if ref.has_transparency_data else "RGB")
    elif ref.mode == "1":
        ref = ref.convert("L")
    elif ref.mode == "YCbCr":
        ref = ref.convert("RGB")
    perfil = ref.info.get("icc_profile")
    if perfil:
        alfa = ref.getchannel("A") if "A" in ref.getbands() else None
        base = ref.convert("RGB" if ref.mode == "RGBA" else "L") if alfa else ref
        try:
            ref = ImageCms.profileToProfile(
                base, BytesIO(perfil), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        except (ImageCms.PyCMSError, OSError, ValueError) as exc:
            raise ValueError("Não foi possível converter o perfil ICC para sRGB") from exc
        if alfa:
            ref.putalpha(alfa)
    elif ref.mode == "CMYK":
        raise ValueError("CMYK sem perfil ICC. Converta para sRGB antes de enviar.")
    return ref
