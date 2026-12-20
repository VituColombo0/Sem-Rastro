"""Registro das execuções das baterias, inclusive entradas e ambiente."""

import platform
import statistics
import subprocess
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import numpy as np

from .arquivos import publicar_json
from .detectores import REV_CLASSIF
from .pipeline import executar
from .plugins.regeneracao import Regeneracao


def resumo_tempo(linhas):
    valores = [r["segundos"] for r in linhas]
    medidos = valores[1:]
    return {
        "primeira_s": valores[0] if valores else None,
        "mediana_s": statistics.median(medidos) if medidos else None,
        "p95_s": float(np.percentile(medidos, 95)) if medidos else None,
        "n_sem_primeira": len(medidos),
    }


def referencia(caminho):
    return {"arquivo": caminho.name, "sha256": sha256(caminho.read_bytes()).hexdigest()}


def medir(imagem, etapas):
    inicio = perf_counter()
    saida = executar(imagem, etapas)
    tempo = perf_counter() - inicio
    return saida, {
        "segundos": round(tempo, 6),
        "saida_sha256": sha256(saida.png).hexdigest(),
        "relatorio": saida.relatorio,
    }


def _git(raiz, *args):
    try:
        return subprocess.check_output(
            ["git", "-C", str(raiz), *args], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def nova_execucao(destino, nome):
    agora = datetime.now(timezone.utc)
    caminho = Path(destino) / f"{nome}-{agora.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
    caminho.mkdir(parents=True)
    raiz = Path(__file__).resolve().parents[1]
    pacotes = {}
    for p in [
        "semrastro",
        "pillow",
        "scikit-image",
        "numpy",
        "c2pa-python",
        "opencv-python",
        "trustmark",
        "invisible-watermark",
        "torch",
        "torchvision",
        "torchmetrics",
        "onnxruntime",
        "diffusers",
        "accelerate",
        "transformers",
    ]:
        try:
            pacotes[p] = version(p)
        except PackageNotFoundError:
            pacotes[p] = None
    codigo = sorted((raiz / "semrastro").rglob("*.py")) + sorted((raiz / "bateria").glob("*.py"))
    ambiente = {
        "data": agora.isoformat(),
        "python": platform.python_version(),
        "pacotes": pacotes,
        "commit_base": _git(raiz, "rev-parse", "HEAD"),
        "alteracoes_locais": bool(_git(raiz, "status", "--porcelain")),
        "fontes": {str(f.relative_to(raiz)): referencia(f)["sha256"] for f in codigo},
        "modelos": {
            "stabilityai/sd-turbo": Regeneracao.revisao,
            "umm-maybe/AI-image-detector": REV_CLASSIF,
            "trustmark": "Q",
            "lpips": "alex-v0.1",
        },
        "tempo": "Somente o pipeline. Primeira chamada por grupo separada. Demais chamadas usam cache compartilhado.",
    }
    publicar_json(caminho / "ambiente.json", ambiente)
    return caminho


def amostras(pasta, extensoes):
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise ValueError(f"Pasta ausente: {pasta}")
    arquivos = sorted(f for f in pasta.iterdir() if f.is_file() and f.suffix.lower() in extensoes)
    if not arquivos:
        raise ValueError(f"Nenhum arquivo compatível em {pasta}")
    return arquivos
