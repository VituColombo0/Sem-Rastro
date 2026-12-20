"""LPIPS v0.1 com AlexNet e os pesos de calibração do TorchMetrics."""

import math
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from io import BytesIO

import numpy as np
from PIL import Image

# Ativo empacotado no torchmetrics 1.9.0. Não recebe arquivos ou caminhos do usuário.
_CALIBRACAO = "df73285e35b22355a2df87cdb6b70b343713b667eddbda73e1977e0c860835c0"
REDE = "LPIPS-Alex/v0.1"
META_LPIPS = 0.10
META_SSIM = 0.85


def atende_metas(ssim, distancia, minimo=META_SSIM, maximo=META_LPIPS):
    """As duas desigualdades são estritas. Não arredonde antes da decisão."""
    return (
        ssim is not None
        and distancia is not None
        and math.isfinite(ssim)
        and math.isfinite(distancia)
        and ssim > minimo
        and distancia < maximo
    )


@lru_cache(maxsize=1)
def _rede():
    import torch
    from torchmetrics.functional.image.lpips import _LPIPS

    pesos = (files("torchmetrics.functional.image") / "lpips_models" / "alex.pth").read_bytes()
    if sha256(pesos).hexdigest() != _CALIBRACAO:
        raise RuntimeError("Calibração LPIPS diferente da versão validada")
    # Formato legado pré-1.6. Apenas os bytes acima, após verificar o SHA-256 fixo.
    tensores = torch.load(BytesIO(pesos), map_location="cpu", weights_only=False)
    rede = _LPIPS(net="alex", pretrained=False, pnet_rand=False)
    esperados = {f"lin{i}.model.1.weight" for i in range(5)}
    if set(tensores) != esperados:
        raise RuntimeError("Pesos incompletos do LPIPS")
    for i in range(5):
        rede.lins[i].load_state_dict(
            {"model.1.weight": tensores[f"lin{i}.model.1.weight"]}, strict=True
        )
    return rede.eval().requires_grad_(False).to("cuda" if torch.cuda.is_available() else "cpu")


def lpips(entrada: Image.Image, saida: Image.Image) -> float:
    """Distância por par, sem média acumulada. Compara RGB, sem o canal alfa."""
    import torch

    if entrada.size != saida.size:
        raise ValueError("Geometrias distintas no LPIPS")
    rede = _rede()
    dispositivo = next(rede.parameters()).device

    def converter(img):
        rgb = img.convert("RGB")
        # Limite de memória para entradas grandes e domínio mínimo da AlexNet.
        if max(rgb.size) > 1024:
            rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        if min(rgb.size) < 64:
            rgb = rgb.resize(tuple(max(64, n) for n in rgb.size), Image.Resampling.BICUBIC)
        a = torch.from_numpy(np.array(rgb, copy=True)).permute(2, 0, 1).unsqueeze(0)
        return a.to(dispositivo, dtype=torch.float32).div_(127.5).sub_(1)

    with torch.inference_mode():
        valor = rede(converter(entrada), converter(saida)).item()
    if not math.isfinite(valor):
        raise RuntimeError("Componente LPIPS não finita")
    return float(valor)
