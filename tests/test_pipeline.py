from PIL import Image, PngImagePlugin
from semrastro.pipeline import processar

def imagem_com_metadados():
    img = Image.new("RGB", (64, 64), (120, 80, 200))
    meta = PngImagePlugin.PngInfo(); meta.add_text("parameters", "prompt: gato, Steps: 20")
    import io; b = io.BytesIO(); img.save(b, "PNG", pnginfo=meta); b.seek(0)
    return Image.open(b)

def test_remove_metadados_png():
    img = imagem_com_metadados()
    assert "parameters" in img.info
    nova, rel = processar(img, ["metadados"])
    assert not rel["depois"]["tem_metadados"]
    assert rel["qualidade"]["ssim"] > 0.99

def test_ruido_mantem_qualidade():
    _, rel = processar(imagem_com_metadados(), ["metadados", "ruido_camera"])
    assert rel["qualidade"]["ssim"] > 0.8
