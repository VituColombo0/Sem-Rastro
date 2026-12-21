from importlib.util import find_spec

import pytest
from PIL import Image, PngImagePlugin

from semrastro.pipeline import processar


def imagem_com_metadados():
    img = Image.new("RGB", (64, 64), (120, 80, 200))
    meta = PngImagePlugin.PngInfo()
    meta.add_text("parameters", "prompt: gato, Steps: 20")
    import io

    b = io.BytesIO()
    img.save(b, "PNG", pnginfo=meta)
    b.seek(0)
    return Image.open(b)


def test_remove_metadados_png():
    img = imagem_com_metadados()
    assert "parameters" in img.info
    _nova, rel = processar(img, ["metadados"])
    assert not rel["depois"]["tem_metadados"]
    assert rel["qualidade"]["ssim"] > 0.99


def test_ruido_mantem_qualidade():
    _, rel = processar(imagem_com_metadados(), ["metadados", "ruido_camera"])
    assert rel["qualidade"]["ssim"] > 0.8


@pytest.mark.skipif(
    find_spec("imwatermark") is None,
    reason="Integração DWT requer o extra completo ou bateria",
)
def test_detector_marca_dwt():
    import numpy as np

    from semrastro import detectores as D

    rng = np.random.default_rng(0)
    img = Image.fromarray(rng.integers(0, 255, (256, 256, 3), dtype=np.uint8))
    assert D.marca_dwt(D.inserir_marca_dwt(img))["marca_presente"]


def test_sem_metadados_apos_ruido():
    _, rel = processar(imagem_com_metadados(), ["ruido_camera"])
    assert not rel["depois"]["tem_metadados"]


def test_rotacao_exif_aplicada():
    import io

    img = Image.new("RGB", (40, 20), (10, 200, 10))
    exif = img.getexif()
    exif[0x0112] = 6  # rotacionar 90°
    b = io.BytesIO()
    img.save(b, "JPEG", exif=exif)
    b.seek(0)
    nova, rel = processar(Image.open(b), ["metadados"])
    assert nova.size == (20, 40) and rel["arquivo_final"]["limpo"]
