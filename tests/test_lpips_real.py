"""LPIPS real (AlexNet + calibração do TorchMetrics), sem o substituto do conftest.

Usa os pesos da AlexNet do torchvision (baixados uma vez para o cache do torch); por isso
leva o marcador ``modelo``. Roda em CPU para não disputar a GPU e dar o mesmo número em
qualquer máquina.
"""

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("torch")
pytest.importorskip("torchvision")
pytest.importorskip("torchmetrics")

import torch  # noqa: E402

from semrastro import percepcao  # noqa: E402

pytestmark = pytest.mark.modelo


@pytest.fixture
def cpu(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    percepcao._rede.cache_clear()
    yield
    percepcao._rede.cache_clear()


def _textura(tamanho=(96, 80), semente=0):
    rng = np.random.default_rng(semente)
    base = rng.integers(0, 256, (tamanho[1] // 8, tamanho[0] // 8, 3), dtype=np.uint8)
    return Image.fromarray(base).resize(tamanho, Image.Resampling.BICUBIC)


def _ruido(img, desvio, semente=1):
    rng = np.random.default_rng(semente)
    a = np.asarray(img, dtype=np.float32) + rng.normal(0, desvio, (img.height, img.width, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def test_identica_da_zero_e_ruido_forte_passa_da_meta(cpu):
    img = _textura()
    assert percepcao.lpips(img, img.copy()) < 1e-6
    leve = percepcao.lpips(img, _ruido(img, 2))
    forte = percepcao.lpips(img, _ruido(img, 60))
    assert 0 < leve < 0.05
    assert forte > percepcao.META_LPIPS
    assert next(percepcao._rede().parameters()).device.type == "cpu"


def test_igual_ao_lpips_de_referencia_do_torchmetrics(cpu, monkeypatch):
    """Confere escala ([-1, 1]) e ordem dos canais contra a implementação de referência."""
    from torchmetrics.functional.image import learned_perceptual_image_patch_similarity

    # _rede() confere o SHA-256 fixo do alex.pth empacotado. Só depois disso a referência
    # pode carregar o mesmo arquivo no formato legado (o torch >= 2.6 recusa por padrão).
    percepcao._rede()
    carregar = torch.load
    monkeypatch.setattr(torch, "load", lambda *a, **k: carregar(*a, **{**k, "weights_only": False}))
    a, b = _textura(semente=3), _ruido(_textura(semente=3), 25)

    def tensor(img):
        return torch.from_numpy(np.asarray(img, dtype=np.float32) / 255).permute(2, 0, 1)[None]

    referencia = learned_perceptual_image_patch_similarity(
        tensor(a), tensor(b), net_type="alex", normalize=True
    ).item()
    assert percepcao.lpips(a, b) == pytest.approx(referencia, rel=1e-4, abs=1e-6)


def test_alfa_ignorado_e_tamanhos_extremos(cpu):
    img = _textura()
    outra = _ruido(img, 20)
    rgba = img.convert("RGBA")
    rgba.putalpha(0)
    assert percepcao.lpips(rgba, outra) == pytest.approx(percepcao.lpips(img, outra), abs=1e-6)
    pequena = _textura((40, 24))
    assert percepcao.lpips(pequena, pequena.copy()) < 1e-6
    grande = _textura((1100, 160))
    assert 0 < percepcao.lpips(grande, _ruido(grande, 20)) < 1
    with pytest.raises(ValueError):
        percepcao.lpips(img, pequena)
