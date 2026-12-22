import numpy as np
from PIL import Image

from bateria import espectro
from semrastro.pipeline import COMPLETO, planejar
from semrastro.plugins.dessincronizar import Dessincronizar


def _foto(seed=1):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (32, 32, 3), dtype=np.uint8)
    return Image.fromarray(base).resize((256, 256), Image.BICUBIC)


def test_ordem_geometria_primeiro():
    assert [p.nome for p in planejar(["cego", "dessincronizar"])] == list(COMPLETO)


def test_deterministico_e_sem_valores_no_relatorio():
    img = _foto()
    a = Dessincronizar().aplicar(img)
    b = Dessincronizar().aplicar(img)
    assert a.imagem.tobytes() == b.imagem.tobytes()
    assert a.imagem.size == img.size and a.imagem.mode == img.mode
    assert a.relatorio["aplicada"] and not a.relatorio["valores_registrados"]
    assert a.imagem.tobytes() != img.tobytes()


def test_preserva_alfa_e_ignora_imagem_pequena():
    rgba = _foto().convert("RGBA")
    assert Dessincronizar().aplicar(rgba).imagem.mode == "RGBA"
    pequena = Image.new("RGB", (32, 32))
    assert not Dessincronizar().aplicar(pequena).relatorio["aplicada"]


def test_desalinha_marca_espectral():
    img = _foto(3).resize((512, 512))
    bits = np.random.default_rng(5).integers(0, 2, espectro.BITS)
    marcada = espectro.marcar(img, bits)
    assert (espectro.ler(marcada, espectro.BITS) == bits).mean() >= 0.85
    saida = Dessincronizar().aplicar(marcada).imagem
    assert (espectro.ler(saida, espectro.BITS) == bits).mean() < 0.85
