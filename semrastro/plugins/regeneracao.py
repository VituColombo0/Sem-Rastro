"""Regeneração por difusão (img2img em força baixa). Precisa do extra [difusao] e de GPU."""

import json
import os
import re
from typing import ClassVar

from PIL import Image

from . import Plugin, Resultado, registrar

_PIPE = {}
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


@registrar
class Regeneracao(Plugin):
    nome = "regeneracao"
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
        if self.params["modelo"] not in modelos():
            raise ValueError("Modelo não cadastrado")
        self.revisao = modelos()[self.params["modelo"]]

    parametros: ClassVar[dict] = {
        "modelo": "stabilityai/sd-turbo",
        "forca": 0.12,
        "passos": 4,
        "semente": 0,
        "max_lado": 1024,
    }

    def aplicar(self, img):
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
            _PIPE[chave] = AutoPipelineForImage2Image.from_pretrained(
                p["modelo"], revision=self.revisao, dtype=dt, use_safetensors=True
            ).to(dev)
            _PIPE[chave].vae.enable_tiling()  # imagens grandes sem estourar a memória
        pipe = _PIPE[chave]
        x = img.convert("RGB").resize(tamanho, Image.Resampling.LANCZOS)
        g = torch.Generator(pipe.device).manual_seed(p["semente"])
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
        return Resultado(
            out,
            {
                **p,
                "revisao": self.revisao,
                "passos_efetivos": max(p["passos"], int(1 / p["forca"]) + 1),
            },
        )
