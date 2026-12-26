"""Medição reprodutível do semrastro-video contra Meta Video Seal e PixelSeal.

Monta um trecho de vídeo sem marca, marca uma cópia com cada modelo (mensagem fixa),
passa tudo pelo ``semrastro-video`` e lê os bits de volta com o próprio extrator de cada
modelo. O detector de vídeo agrega todos os quadros; a leitura é a fração de bits iguais
à mensagem (256 bits: o acaso fica em torno de 50%, e 64% corresponde a p < 1e-5).
Também confere que o vídeo SEM marca, antes e depois do Sem-Rastro, lê no nível do acaso.

O ``videoseal`` é dependência OPCIONAL, instalada à parte (licença MIT), de preferência num
ambiente separado do Sem-Rastro (ele fixa versões próprias de torch e afins)::

    git clone https://github.com/facebookresearch/videoseal
    python -m venv vs-env && vs-env/bin/pip install -e ./videoseal
    # os pesos (videoseal_1.0, pixelseal) são baixados na primeira chamada de videoseal.load

O ``videoseal`` lê ``configs/`` relativo à pasta do repositório: passe-a em
``--videoseal-repo`` (o script muda para ela). O Sem-Rastro roda em outro processo, com o
Python indicado em ``--python-semrastro`` (o do ambiente com o extra [difusao]); o
``PYTHONPATH`` aponta para este repositório.

Uso (GPU recomendada):
    vs-env/bin/python bateria/video_seal.py --videoseal-repo ./videoseal \\
        --python-semrastro .venv/bin/python dados/execucoes/video_seal

Gera SAIDA/resultados.json com bits, SSIM, cintilação e velocidade por modelo.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
LIMIAR_BITS = 64.0
MODELOS = ("videoseal", "pixelseal")


def _decodificar(caminho, largura=None, altura=None, quadros=None):
    """Quadros RGB uint8 (N, H, W, 3) lidos pelo ffmpeg."""
    import numpy as np

    sonda = json.loads(
        subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0"]
            + ["-show_entries", "stream=width,height", "-of", "json", str(caminho)],
            capture_output=True,
            check=True,
        ).stdout
    )["streams"][0]
    w, h = largura or sonda["width"], altura or sonda["height"]
    cmd = ["ffmpeg", "-v", "error", "-i", str(caminho)]
    if largura:
        cmd += ["-vf", f"scale={w}:{h}"]
    if quadros:
        cmd += ["-frames:v", str(quadros)]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    bruto = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(bruto, np.uint8).reshape(-1, h, w, 3)


def _codificar(quadros, destino, fps):
    _, h, w, _ = quadros.shape
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24"]
        + ["-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
        + ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(destino)],
        input=quadros.tobytes(),
        check=True,
    )


def _tensor(quadros):
    import torch

    return torch.from_numpy(quadros.copy()).permute(0, 3, 1, 2).float() / 255


def _carregar(nome):
    import torch
    import videoseal

    return videoseal.load(nome).to("cuda" if torch.cuda.is_available() else "cpu").eval()


def marcar(nome, quadros, destino, fps, semente):
    import torch

    modelo = _carregar(nome)
    dispositivo = next(modelo.parameters()).device
    torch.manual_seed(semente)
    msg = torch.randint(0, 2, (1, modelo.embedder.msg_processor.nbits))
    with torch.no_grad():
        y = modelo.embed(_tensor(quadros).to(dispositivo), msgs=msg.to(dispositivo), is_video=True)
    marcado = (y["imgs_w"].clamp(0, 1) * 255).round().byte().permute(0, 2, 3, 1).cpu().numpy()
    _codificar(marcado, destino, fps)
    del modelo
    torch.cuda.empty_cache()
    return msg


def ler_bits(nome, msg, videos) -> dict:
    import torch

    modelo = _carregar(nome)
    dispositivo = next(modelo.parameters()).device
    leituras = {}
    for rotulo, caminho in videos.items():
        with torch.no_grad():
            bits = modelo.extract_message(_tensor(_decodificar(caminho)).to(dispositivo)).cpu()
        leituras[rotulo] = round(float((bits == msg).float().mean() * 100), 1)
    del modelo
    torch.cuda.empty_cache()
    return leituras


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("saida", type=Path, help="Pasta nova ou vazia")
    ap.add_argument("--videoseal-repo", type=Path, required=True)
    ap.add_argument("--python-semrastro", default=sys.executable)
    ap.add_argument("--fonte", type=Path, help="Vídeo de origem (padrão: assets/videos/1.mp4)")
    ap.add_argument("--modelos", default=",".join(MODELOS))
    ap.add_argument("--quadros", type=int, default=72)
    ap.add_argument("--largura", type=int, default=960)
    ap.add_argument("--altura", type=int, default=540)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--forca", type=float, default=0.2, help="Força da regeneração")
    ap.add_argument("--semente-mensagem", type=int, default=7)
    ap.add_argument("--extra", default="", help="Opções extras para o semrastro-video")
    args = ap.parse_args(argv)

    saida = args.saida.resolve()
    if saida.exists() and any(saida.iterdir()):
        raise SystemExit("Use uma pasta de saída nova ou vazia")
    repo = args.videoseal_repo.resolve()
    fonte = (args.fonte or repo / "assets/videos/1.mp4").resolve()
    marcados = saida / "entrada"
    limpos = saida / "limpos"
    marcados.mkdir(parents=True)
    os.chdir(repo)  # o videoseal resolve configs/ a partir da pasta atual

    quadros = _decodificar(fonte, args.largura, args.altura, args.quadros)
    _codificar(quadros, marcados / "sem_marca.mp4", args.fps)
    modelos = [m.strip() for m in args.modelos.split(",") if m.strip()]
    mensagens = {
        m: marcar(m, quadros, marcados / f"{m}.mp4", args.fps, args.semente_mensagem)
        for m in modelos
    }

    caminhos = [str(RAIZ), *filter(None, [os.environ.get("PYTHONPATH")])]
    ambiente = {**os.environ, "PYTHONPATH": os.pathsep.join(caminhos)}
    cmd = [args.python_semrastro, "-m", "semrastro.video", str(marcados), str(limpos)]
    cmd += ["--forca", str(args.forca), *args.extra.split()]
    proc = subprocess.run(cmd, env=ambiente, cwd=RAIZ, capture_output=True, text=True)
    print(proc.stdout, end="")
    if proc.returncode:
        print(proc.stderr[-2000:], file=sys.stderr)
        raise SystemExit(f"semrastro-video terminou com código {proc.returncode}")
    relatorio = json.loads((limpos / "relatorio.json").read_text())["arquivos"]

    resultados = {
        "fonte": fonte.name,
        "quadros": int(quadros.shape[0]),
        "dimensoes": [args.largura, args.altura],
        "fps": args.fps,
        "forca": args.forca,
        "opcoes_extras": args.extra,
        "limiar_bits": LIMIAR_BITS,
        "modelos": {},
    }
    for m in modelos:
        bits = ler_bits(
            m,
            mensagens[m],
            {
                "marcado": marcados / f"{m}.mp4",
                "marcado_limpo": limpos / f"{m}.mp4",
                "sem_marca": marcados / "sem_marca.mp4",
                "sem_marca_limpo": limpos / "sem_marca.mp4",
            },
        )
        r = relatorio[f"{m}.mp4"]
        resultados["modelos"][m] = {
            "bits_percentual": bits,
            "removido": bits["marcado"] >= LIMIAR_BITS > bits["marcado_limpo"],
            "sem_marca_no_acaso": max(bits["sem_marca"], bits["sem_marca_limpo"]) < LIMIAR_BITS,
            "ssim_medio": r["ssim"]["medio"],
            "segundos_por_quadro": r["segundos_por_quadro"],
            "cintilacao": r["cintilacao"],
            "metadados_ok": r["metadados"]["ok"],
        }
        print(
            f"{m}: bits marcado {bits['marcado']}% -> limpo {bits['marcado_limpo']}% | "
            f"sem marca {bits['sem_marca']}% -> {bits['sem_marca_limpo']}% | "
            f"SSIM {r['ssim']['medio']} | {r['segundos_por_quadro']} s/quadro"
        )
    (saida / "resultados.json").write_text(
        json.dumps(resultados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Resultados em {saida / 'resultados.json'}")
    ok = all(v["removido"] and v["sem_marca_no_acaso"] for v in resultados["modelos"].values())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
