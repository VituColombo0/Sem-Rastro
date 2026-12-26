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
# Contêineres com uma imagem principal e secundárias (prévias, mapas de ganho HDR,
# outras vistas). Só a principal é processada; animações continuam recusadas.
MULTI_PRINCIPAL = {"MPO", "HEIF"}
MODOS_8_BITS = {"RGB", "RGBA", "L", "LA"}


class LimiteImagem(ValueError):
    pass


def secundarias(img):
    """Quantas imagens além da principal um MPO ou HEIF traz (descartadas na saída)."""
    if img.format not in MULTI_PRINCIPAL:
        return 0
    return max(0, getattr(img, "n_frames", 1) - 1)


def bits_originais(img):
    """Profundidade declarada pelo arquivo (o HEIF de 10 bits chega já em 8 bits)."""
    return img.info.get("bit_depth", 8)


def principal(img):
    """Posiciona o arquivo na imagem principal do contêiner."""
    if img.format == "MPO":
        img.seek(0)  # a MPF lista a principal primeiro
    elif img.format == "HEIF" and not img.info.get("primary", True):
        for quadro in range(img.n_frames):
            img.seek(quadro)
            if img.info.get("primary"):
                break
    return img


def validar(img, limite=MAX_PIXELS):
    principal(img)
    if min(img.size) < 1 or max(img.size) > MAX_LADO or img.width * img.height > limite:
        raise LimiteImagem(f"Limite de {limite} pixels e {MAX_LADO} por lado")
    multi = getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) != 1
    if multi and img.format not in MULTI_PRINCIPAL:
        raise ValueError("Entradas animadas ou multipágina não são aceitas. Exporte um quadro.")
    if img.mode not in {"I;16", "I;16L", "I;16B"}:
        profundidade = bits_originais(img)
        if img.format == "HEIF" and img.mode in MODOS_8_BITS:
            profundidade = 8  # o decodificador já reduziu para 8 bits por canal
        if (
            profundidade > 8
            or any(isinstance(t.args, str) and ";16" in t.args for t in getattr(img, "tile", []))
            or max(getattr(img, "tag_v2", {}).get(258, (8,))) > 8
        ):
            raise ValueError("Profundidade multicanal acima de 8 bits não suportada")


def normalizar(img):
    """Aplica a orientação e estabelece o espaço usado por filtros e métricas."""
    ref = ImageOps.exif_transpose(principal(img))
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
    return zerar_invisiveis(ref)


def zerar_invisiveis(img):
    """Zera a cor dos pixels com alfa 0. A imagem vista não muda, mas o conteúdo
    que uma edição deixou sob áreas transparentes não segue para a saída."""
    if "A" not in img.getbands():
        return img
    a = np.asarray(img)
    transparentes = a[..., -1] == 0
    if not transparentes.any():
        return img
    a = a.copy()
    a[transparentes, :-1] = 0
    limpa = Image.fromarray(a)
    limpa.info = dict(img.info)
    return limpa
