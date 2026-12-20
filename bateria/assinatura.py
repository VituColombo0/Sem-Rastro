"""Instrumentação do ensaio Stable Signature. Nunca importada pelo processador."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

# Pesos públicos e chave do exemplo de facebookresearch/stable_signature.
ARQUIVOS = {
    "extrator.onnx": "6ad0dae1beeac67be2534e17a4b14d8ba8150976c55559b9a9db596d164e4b3e",
    "sd2_decoder.pth": "36f3a926ba080a0fe29952cd3895661736da68619a71c8166d5c44de3612965a",
    "dec_48b_whit.torchscript.pt": "77cd0a2040b9391233bbcd79c1adf00816b196089cbb844da40035f854637a04",
}
CHAVE = "111010110101000001010111010011010100010000100111"
REVISAO = "b261bac6fd2cf515557d5d0707481eafa0485ec2"


def _dados(pasta, nome):
    dados = (Path(pasta) / nome).read_bytes()
    if sha256(dados).hexdigest() != ARQUIVOS[nome]:
        raise ValueError(f"Pesos não reconhecidos em {nome}")
    return BytesIO(dados)


class Assinatura:
    """Aplica o decoder SD2 a um latente VAE, sem treinar sobre os dados de prova."""

    def __init__(self, pasta):
        import torch
        from diffusers import AutoencoderKL
        from diffusers.loaders.single_file_utils import convert_ldm_vae_checkpoint

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        vae = AutoencoderKL.from_pretrained(
            "stabilityai/sd-turbo", subfolder="vae", revision=REVISAO, use_safetensors=True
        )
        pesos = torch.load(_dados(pasta, "sd2_decoder.pth"), map_location="cpu", weights_only=True)
        convertidos = convert_ldm_vae_checkpoint(pesos, vae.config)
        esperados = {k for k in vae.state_dict() if k.startswith(("decoder.", "post_quant_conv."))}
        if set(convertidos) != esperados or len(pesos) != len(convertidos):
            raise RuntimeError("Decoder incompatível com o VAE")
        vae.load_state_dict(convertidos, strict=False)
        self.vae = vae.eval().requires_grad_(False).to(self.device)
        import onnxruntime as ort

        opcoes = ort.SessionOptions()
        opcoes.intra_op_num_threads = 2
        self.extrator = ort.InferenceSession(
            _dados(pasta, "extrator.onnx").getvalue(),
            sess_options=opcoes,
            providers=["CPUExecutionProvider"],
        )

    def _tensor(self, img):
        import torch

        return (
            torch.from_numpy(np.array(img.convert("RGB")))
            .permute(2, 0, 1)
            .unsqueeze(0)
            .to(self.device, dtype=torch.float32)
            / 255
        )

    def marcar(self, img):
        import torch

        with torch.inference_mode():
            x = self.vae.encode(self._tensor(img) * 2 - 1).latent_dist.mode()
            y = self.vae.decode(x).sample.clamp(-1, 1)[0]
            a = ((y + 1) * 127.5).round().permute(1, 2, 0).byte().cpu().numpy()
        return Image.fromarray(a)

    def ler(self, img):
        import torch

        with torch.inference_mode():
            x = self._tensor(img)
            media = x.new_tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
            desvio = x.new_tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)
            entrada = ((x - media) / desvio).cpu().numpy()
            logitos = self.extrator.run(["logitos"], {"imagem": entrada})[0]
            if logitos.size != len(CHAVE) or not np.isfinite(logitos).all():
                raise ValueError("Saída inválida do extrator Stable Signature")
            return logitos.flatten() > 0
