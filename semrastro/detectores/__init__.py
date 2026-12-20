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
