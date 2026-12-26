"""Regeneração por difusão (img2img em força baixa) com o extra [difusao] em CPU ou CUDA."""

import json
import os
import re
import secrets
from threading import Lock
from typing import ClassVar

from PIL import Image

from . import Plugin, Resultado, registrar

_PIPE = {}
_LOCK = Lock()
MODELO_BASE = "stabilityai/sd-turbo"
REVISAO_BASE = "b261bac6fd2cf515557d5d0707481eafa0485ec2"


def modelos():
    """O administrador aprova cada par de repositório e revisão no servidor."""
    extras = json.loads(os.getenv("SEMRASTRO_MODELOS", "{}"))
    if not isinstance(extras, dict) or MODELO_BASE in extras:
        raise ValueError("Configuração de modelos inválida")
    for nome, rev in extras.items():
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_][a-zA-Z0-9._-]*", nome)
            or not isinstance(rev, str)
            or not re.fullmatch(r"[0-9a-f]{40}", rev)
        ):
            raise ValueError("Use identificador de modelo e revisão Git completa")
    return {MODELO_BASE: REVISAO_BASE, **extras}


def _reconstruir(vae, entrada, tamanho):
    """Referência de detalhe do mesmo VAE, sem amostragem nem outra difusão."""
    import numpy as np
    import torch

    with torch.inference_mode():
        rgb = torch.from_numpy(np.array(entrada)).permute(2, 0, 1).unsqueeze(0)
        x = rgb.to(vae.device, dtype=torch.float32).div_(127.5).sub_(1).to(vae.dtype)
        latente = vae.encode(x).latent_dist.mode()
        y = vae.decode(latente).sample.float()[0]
        if not torch.isfinite(y).all():
            raise ValueError("Reconstrução VAE com valores não finitos")
        a = ((y + 1) * 127.5).round().clamp(0, 255).permute(1, 2, 0).byte().cpu().numpy()
    return Image.fromarray(a).resize(tamanho, Image.Resampling.LANCZOS)


@registrar
class Regeneracao(Plugin):
    nome = "regeneracao"
    com_guia = False
    requer = ("torch", "diffusers", "transformers", "accelerate")
    limites: ClassVar[dict] = {
        "forca": (0.01, 1),
        "passos": (1, 100),
        "semente": (0, 2**63 - 1),
        "max_lado": (8, 1024),
    }
    revisao = REVISAO_BASE

    def __init__(self, **params):
        super().__init__(**params)
        catalogo = modelos()
        if self.params["modelo"] not in catalogo:
            raise ValueError("Modelo não cadastrado")
        self.revisao = catalogo[self.params["modelo"]]

    parametros: ClassVar[dict] = {
        "modelo": "stabilityai/sd-turbo",
        "forca": 0.12,
        "passos": 4,
        # None: semente sorteada a cada chamada e não registrada (um ruído latente
        # fixo seria o mesmo em toda imagem do mesmo tamanho). Informe um inteiro
        # para repetir uma execução.
        "semente": None,
        "max_lado": 1024,
    }

    def aplicar(self, img):
        # O escalonador do Diffusers mantém estado entre os passos de uma
        # chamada. A biblioteca também pode ser usada fora da fila da API.
        with _LOCK:
            return self._aplicar(img)

    def _aplicar(self, img):
        w, h = img.size
        f = min(1.0, self.params["max_lado"] / max(w, h))
        tamanho = (int(w * f) // 8 * 8, int(h * f) // 8 * 8)
        if min(tamanho) < 8:
            raise ValueError("Imagem pequena ou estreita demais para regeneração")
        import torch
        from diffusers import AutoPipelineForImage2Image

        p = self.params
        chave = (p["modelo"], self.revisao)
        if chave not in _PIPE:
            _PIPE.clear()
            dev = "cuda" if torch.cuda.is_available() else "cpu"
            dt = torch.float16 if dev == "cuda" else torch.float32
            modelo = AutoPipelineForImage2Image.from_pretrained(
                p["modelo"], revision=self.revisao, dtype=dt, use_safetensors=True
            ).to(dev)
            modelo.vae.enable_tiling()
            _PIPE[chave] = modelo
        pipe = _PIPE[chave]
        x = img.convert("RGB").resize(tamanho, Image.Resampling.LANCZOS)
        semente = secrets.randbits(63) if p["semente"] is None else p["semente"]
        g = torch.Generator(pipe.device).manual_seed(semente)
        out = (
            pipe(
                prompt="",
                image=x,
                strength=p["forca"],
                num_inference_steps=max(p["passos"], int(1 / p["forca"]) + 1),
                guidance_scale=0.0,
                generator=g,
            )
            .images[0]
            .resize((w, h), Image.LANCZOS)
        )
        guia = None
        if self.com_guia and p["modelo"] == MODELO_BASE:
            guia = _reconstruir(pipe.vae, x, (w, h))
        return Resultado(
            out,
            {
                **p,
                "revisao": self.revisao,
                "passos_efetivos": max(p["passos"], int(1 / p["forca"]) + 1),
            },
            guia=guia,
        )
