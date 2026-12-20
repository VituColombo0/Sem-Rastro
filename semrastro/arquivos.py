"""Publicação local sem substituir um destino existente."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def publicar(destino: Path, dados: bytes):
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=destino.parent, delete=False)
    try:
        with tmp:
            tmp.write(dados)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.link(tmp.name, destino)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def publicar_json(destino, valor):
    dados = json.dumps(valor, indent=2, ensure_ascii=False, allow_nan=False)
    publicar(destino, (dados + "\n").encode("utf-8"))
