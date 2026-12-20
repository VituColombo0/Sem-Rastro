"""Detectores usados na bateria de testes. Cada um devolve {nome: valor}."""
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity, peak_signal_noise_ratio

def metadados(img: Image.Image) -> dict:
    info = {k for k in img.info if k != "dpi"}
    return {"tem_metadados": bool(info or img.getexif()), "chaves": sorted(info)}

def qualidade(orig: Image.Image, nova: Image.Image) -> dict:
    a = np.asarray(orig.convert("RGB")); b = np.asarray(nova.convert("RGB").resize(orig.size))
    return {"ssim": round(float(structural_similarity(a, b, channel_axis=2)), 4),
            "psnr": round(float(peak_signal_noise_ratio(a, b)), 2)}

MARCA_TESTE = "SEMRASTRO"  # 9 bytes = 72 bits

def inserir_marca_dwt(img: Image.Image, texto: str = MARCA_TESTE) -> Image.Image:
    """Insere marca invisível DWT-DCT-SVD (a mesma família usada pelo Stable Diffusion). Só para a bateria."""
    import cv2
    from imwatermark import WatermarkEncoder
    enc = WatermarkEncoder(); enc.set_watermark("bytes", texto.encode())
    bgr = enc.encode(cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR), "dwtDctSvd")
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))

def marca_dwt(img: Image.Image, texto: str = MARCA_TESTE) -> dict:
    """Porcentagem de bits da marca recuperados (100 = intacta, ~50 = aleatório, ou seja, removida)."""
    import cv2
    from imwatermark import WatermarkDecoder
    dec = WatermarkDecoder("bytes", len(texto) * 8)
    lido = dec.decode(cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR), "dwtDctSvd")
    esp = np.unpackbits(np.frombuffer(texto.encode(), np.uint8))
    got = np.unpackbits(np.frombuffer(bytes(lido), np.uint8))[: len(esp)]
    acerto = float((esp == got).mean() * 100)
    return {"bits_ok_pct": round(acerto, 1), "marca_presente": acerto >= 85}
