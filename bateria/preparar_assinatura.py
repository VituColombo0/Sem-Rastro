"""Prepare o extrator de prova em um ambiente isolado com torch 2.10 e onnx 1.20."""

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen

from .assinatura import ARQUIVOS, _dados


def main():
    import torch

    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", type=Path, default=Path("dados/modelos/stable-signature"))
    pasta = ap.parse_args().pasta
    pasta.mkdir(parents=True, exist_ok=True)
    for nome in ("sd2_decoder.pth", "dec_48b_whit.torchscript.pt"):
        caminho = pasta / nome
        if not caminho.exists():
            with urlopen(
                "https://dl.fbaipublicfiles.com/ssl_watermarking/" + nome, timeout=180
            ) as origem:
                dados = origem.read()
            if sha256(dados).hexdigest() != ARQUIVOS[nome]:
                raise ValueError("Arquivo de modelo não confere")
            with caminho.open("xb") as destino:
                destino.write(dados)
        _dados(pasta, nome)
    extrator = torch.jit.load(
        _dados(pasta, "dec_48b_whit.torchscript.pt"), map_location="cpu"
    ).eval()
    bruto = BytesIO()
    with torch.inference_mode():
        torch.onnx.export(
            extrator,
            (torch.zeros(1, 3, 512, 512),),
            bruto,
            input_names=["imagem"],
            output_names=["logitos"],
            opset_version=17,
            dynamo=False,
        )
    nome = "extrator.onnx"
    if sha256(bruto.getvalue()).hexdigest() != ARQUIVOS[nome]:
        raise ValueError("Confira as versões do conversor e a integridade dos pesos")
    if not (pasta / nome).exists():
        with (pasta / nome).open("xb") as destino:
            destino.write(bruto.getvalue())
    _dados(pasta, nome)
    print("Extrator e decoder verificados")


if __name__ == "__main__":
    main()
