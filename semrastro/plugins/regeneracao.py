"""Regeneração por difusão (img2img em força baixa). Precisa do extra [difusao] e de GPU."""
from PIL import Image
from . import Plugin, Resultado, registrar

_PIPE = {}

@registrar
class Regeneracao(Plugin):
    nome = "regeneracao"
    versao = "0.1.0"
    parametros = {"modelo": "stabilityai/sd-turbo", "forca": 0.12, "passos": 4, "semente": 0, "max_lado": 1024}

    def aplicar(self, img):
        import torch
        from diffusers import AutoPipelineForImage2Image
        p = self.params
        if p["modelo"] not in _PIPE:
            dev = "cuda" if torch.cuda.is_available() else "cpu"
            dt = torch.float16 if dev == "cuda" else torch.float32
            _PIPE[p["modelo"]] = AutoPipelineForImage2Image.from_pretrained(p["modelo"], torch_dtype=dt).to(dev)
            _PIPE[p["modelo"]].vae.enable_tiling()  # imagens grandes sem estourar a memória
        pipe = _PIPE[p["modelo"]]
        w, h = img.size
        f = min(1.0, p["max_lado"] / max(w, h))
        x = img.convert("RGB").resize((int(w * f) // 8 * 8, int(h * f) // 8 * 8), Image.LANCZOS)
        g = torch.Generator(pipe.device).manual_seed(p["semente"])
        out = pipe(prompt="", image=x, strength=p["forca"], num_inference_steps=max(p["passos"], int(1 / p["forca"]) + 1),
                   guidance_scale=0.0, generator=g).images[0].resize((w, h), Image.LANCZOS)
        return Resultado(out, dict(p))
