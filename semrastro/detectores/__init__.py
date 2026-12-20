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

def c2pa_bytes(dados: bytes, mime: str = "image/jpeg") -> dict:
    """Procura manifesto C2PA (Content Credentials) no arquivo."""
    import io, c2pa
    try:
        c2pa.Reader(mime, io.BytesIO(dados))
        return {"c2pa": True}
    except Exception:
        return {"c2pa": False}

_CLASSIF = {}

def parece_ia(img: Image.Image, modelo: str = "umm-maybe/AI-image-detector") -> dict:
    """Probabilidade de 'imagem gerada por IA' segundo um classificador aberto (precisa do extra [difusao])."""
    from transformers import pipeline
    if modelo not in _CLASSIF:
        import torch
        _CLASSIF[modelo] = pipeline("image-classification", model=modelo, device=0 if torch.cuda.is_available() else -1)
    saida = _CLASSIF[modelo](img.convert("RGB"))
    p = next((s["score"] for s in saida if s["label"].lower() in ("artificial", "fake", "ai")), None)
    return {"prob_ia": round(float(p), 3) if p is not None else None}

_TM = {}

def trustmark(img: Image.Image) -> dict:
    """Detecta às cegas a marca d'água TrustMark (Adobe, código aberto)."""
    from trustmark import TrustMark
    if "tm" not in _TM:
        _TM["tm"] = TrustMark(verbose=False, model_type="Q")
    _, presente, _ = _TM["tm"].decode(img.convert("RGB"))
    return {"trustmark": bool(presente)}

def inserir_trustmark(img: Image.Image, texto: str = "semrastro") -> Image.Image:
    trustmark(img)
    return _TM["tm"].encode(img.convert("RGB"), texto)

def verificar_arquivo(dados: bytes) -> dict:
    """Confere o arquivo final byte a byte: sem C2PA, EXIF, XMP, IPTC nem blocos de texto PNG."""
    import io
    marcadores = {"xmp": b"http://ns.adobe.com/xap", "exif": b"Exif\x00\x00", "c2pa_jumbf": b"jumb", "c2pa": b"c2pa",
                  "iptc": b"Photoshop 3.0", "png_texto": b"tEXt", "png_itxt": b"iTXt", "png_ztxt": b"zTXt"}
    achados = sorted(k for k, m in marcadores.items() if m in dados)
    return {"limpo": not achados and not c2pa_bytes(dados, "image/png")["c2pa"], "achados": achados}
