"""Substitutos pequenos para testar contratos sem baixar modelos."""

import os
from importlib.util import find_spec

import pytest

from semrastro.plugins import Resultado
from semrastro.plugins.garantido import Cego
from semrastro.plugins.regeneracao import Regeneracao


@pytest.fixture
def completo_simulado(monkeypatch):
    def reconstruir(self, img):
        return Resultado(img.point(lambda x: x + 1 if x < 255 else 254))

    monkeypatch.setattr(Cego, "faltantes", classmethod(lambda cls: []))
    monkeypatch.setattr(Regeneracao, "aplicar", reconstruir)
    monkeypatch.setattr("semrastro.pipeline.lpips", lambda a, b: 0.02)
    monkeypatch.setattr("semrastro.plugins.garantido.lpips", lambda a, b: 0.02)


# Marcadores para testes que precisam de recursos ausentes na CI (GPU, modelos).
# Só tests/test_lpips_real.py usa `modelo`; o resto roda em CPU, sem rede e sem pesos.


def pytest_configure(config):
    config.addinivalue_line("markers", "gpu: precisa de GPU CUDA (pulado se não houver)")
    config.addinivalue_line(
        "markers",
        "modelo: precisa de pesos de modelo baixados (pulado com HF_HUB_OFFLINE=1 "
        "ou SEMRASTRO_SEM_MODELOS=1)",
    )


def _ligada(nome):
    # Mesmos valores verdadeiros que o huggingface_hub aceita em HF_HUB_OFFLINE.
    return os.environ.get(nome, "").strip().upper() in {"1", "ON", "YES", "TRUE"}


def _tem_cuda():
    if find_spec("torch") is None:
        return False
    try:
        import torch

        return torch.cuda.is_available()
    except Exception:  # torch quebrado ou sem bibliotecas CUDA: trata como sem GPU
        return False


def pytest_collection_modifyitems(config, items):
    sem_modelos = _ligada("HF_HUB_OFFLINE") or _ligada("SEMRASTRO_SEM_MODELOS")
    cuda = None
    for item in items:
        if item.get_closest_marker("gpu"):
            if cuda is None:
                cuda = _tem_cuda()
            if not cuda:
                item.add_marker(pytest.mark.skip(reason="sem GPU CUDA disponível"))
        if sem_modelos and item.get_closest_marker("modelo"):
            item.add_marker(pytest.mark.skip(reason="modelos indisponíveis (modo offline)"))
