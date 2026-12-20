"""Substitutos pequenos para testar contratos sem baixar modelos."""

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
