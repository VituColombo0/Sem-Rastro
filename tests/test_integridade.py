"""Regressões de preservação de arquivos e de representação dos pixels."""

import json
import sys
from io import BytesIO

import c2pa
import numpy as np
import pytest
from PIL import Image, ImageCms, ImageOps, PngImagePlugin

from semrastro import cli
from semrastro import detectores as D
from semrastro.arquivos import publicar
from semrastro.pipeline import FalhaVerificacao, executar


def chamar(monkeypatch, origem, destino):
    monkeypatch.setattr(sys, "argv", ["semrastro", str(origem), str(destino)])
    return cli.main()


def test_parcial_sem_substituir_resultado(monkeypatch, tmp_path):
    entrada = tmp_path / "fotos"
    entrada.mkdir()
    (entrada / "a.png").write_bytes(b"corrompido")
    (entrada / "b.txt").write_text("ignorado")
    Image.new("RGB", (4, 4)).save(entrada / "c.jpg")
    destino = tmp_path / "saida"
    assert chamar(monkeypatch, entrada, destino) == 1
    rel = json.loads((destino / "relatorio.json").read_text())
    assert rel["a.png"]["estado"] == "erro"
    assert rel["c.jpg"]["saida"] == "c.jpg.png"
    assert (destino / "c.jpg.png").is_file()
    assert json.loads((destino / "resumo.json").read_text())["ignorados"] == ["b.txt"]
    antes = (destino / "relatorio.json").read_bytes()
    assert chamar(monkeypatch, entrada, destino) == 2
    assert (destino / "relatorio.json").read_bytes() == antes


def test_vazio_e_sobreposicao(tmp_path, monkeypatch):
    p = tmp_path / "fotos"
    p.mkdir()
    assert chamar(monkeypatch, p, p / "sub") == 2
    assert not (p / "sub").exists()
    assert chamar(monkeypatch, p, tmp_path / "saida") == 2


def test_conflito_detectado_antes_da_escrita(tmp_path, monkeypatch):
    p = tmp_path / "fotos"
    p.mkdir()
    for nome in ("unica.png", "foto.jpg", "foto.jpg.png"):
        Image.new("RGB", (4, 4)).save(p / nome)
    assert chamar(monkeypatch, p, tmp_path / "saida") == 2
    assert not (tmp_path / "saida").exists()


def test_publicacao_sem_sobrescrever(tmp_path):
    f = tmp_path / "foto.png"
    publicar(f, b"primeiro")
    with pytest.raises(FileExistsError):
        publicar(f, b"segundo")
    assert f.read_bytes() == b"primeiro"
    assert list(tmp_path.iterdir()) == [f]


@pytest.mark.parametrize("formato", ["GIF", "TIFF", "WEBP", "PNG"])
def test_multiquadro_rejeitado(formato):
    b = BytesIO()
    Image.new("RGB", (16, 16), "red").save(
        b, formato, save_all=True, append_images=[Image.new("RGB", (16, 16), "blue")], duration=50
    )
    with Image.open(b) as img, pytest.raises(ValueError, match="multipágina"):
        executar(img)


@pytest.mark.parametrize("formato", ["JPEG", "PNG", "WEBP"])
def test_rotacao_antes_do_ruido(formato):
    exif = Image.Exif()
    exif[274] = 6
    b = BytesIO()
    amostra = Image.new("RGB", (40, 24), "red")
    amostra.paste("blue", (0, 0, 12, 12))
    amostra.save(b, formato, exif=exif)
    with Image.open(b) as img:
        ref = ImageOps.exif_transpose(img)
        fixa = {"ruido_camera": {"semente": 0}}  # sem semente o ruído muda a cada chamada
        assert (
            executar(img, ["ruido_camera"], fixa).png == executar(ref, ["ruido_camera"], fixa).png
        )


@pytest.mark.parametrize("modo", ["RGBA", "LA", "P"])
def test_alfa_parcial_com_ruido(modo):
    amostra = Image.new(modo, (32, 24))
    if modo == "P":
        amostra.info["transparency"] = bytes([64] + [255] * 255)
    else:
        amostra.putalpha(64)
    out = executar(amostra, "ruido_camera")
    with Image.open(BytesIO(out.png)) as png:
        assert png.getchannel("A").getextrema() == (64, 64)


def test_cinza_16_bits():
    dados = np.array([[12345, 0], [65535, 33000]], dtype=np.uint16)
    img = Image.fromarray(dados)
    with Image.open(BytesIO(executar(img, "metadados").png)) as png:
        np.testing.assert_array_equal(np.asarray(png), dados)
    with pytest.raises(ValueError, match="16 bits"):
        executar(img, "ruido_camera")


def test_icc_srgb():
    img = Image.new("RGBA", (16, 24), (120, 10, 20, 75))
    img.info["icc_profile"] = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    out = executar(img, "metadados")
    assert out.imagem.getpixel((0, 0)) == (120, 10, 20, 75)
    assert not out.imagem.info
    assert out.relatorio["referencia"]["perfil_convertido"]


@pytest.mark.parametrize("lado", [1, 2, 3, 4, 5, 6])
def test_geometria_minima(lado):
    saida = executar(Image.new("RGB", (lado, 8)), ["ruido_camera"])
    assert saida.imagem.size == (lado, 8)
    assert (saida.relatorio["qualidade"]["ssim"] is None) == (lado < 3)
    json.dumps(saida.relatorio, allow_nan=False)


def test_estrutura_crc_e_fim():
    b = BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("chave", "exemplo")
    img = Image.new("RGB", (16, 24))
    img.save(b, "PNG", pnginfo=meta)
    assert "tEXt" in D.verificar_arquivo(b.getvalue())["achados"]
    ok = executar(img).png
    for caso in (ok[:-1], ok + b"extras", ok[:20] + bytes([ok[20] ^ 1]) + ok[21:]):
        assert D.verificar_arquivo(caso)["estado"] == "invalido"


def test_erro_de_leitura_nao_e_ausencia(monkeypatch):
    dados = executar(Image.new("RGB", (8, 8))).png

    def falha(*args, **kwargs):
        raise OSError("erro controlado")

    monkeypatch.setattr(c2pa, "Reader", falha)
    assert D.c2pa_bytes(dados)["estado"] == "erro"
    assert not D.verificar_arquivo(dados)["limpo"]
    with pytest.raises(FalhaVerificacao):
        executar(Image.new("RGB", (8, 8)))


@pytest.mark.parametrize("formato", ["HEIF", "TIFF", "BMP", "GIF", "JPEG", "WEBP", "PNG"])
def test_formatos_simples(formato):
    b = BytesIO()
    Image.new("RGB", (32, 16), (80, 130, 90)).save(b, formato)
    with Image.open(b) as img:
        resultado = executar(img, "metadados")
    assert resultado.relatorio["qualidade"]["pixels_identicos"]
    assert resultado.relatorio["arquivo_final"]["limpo"]


def test_protege_nomes_de_relatorios(tmp_path, monkeypatch):
    pasta = tmp_path / "fotos" / "relatorio.json"
    pasta.mkdir(parents=True)
    Image.new("RGB", (4, 4)).save(pasta / "uma.png")
    assert chamar(monkeypatch, pasta.parent, tmp_path / "saida") == 2
    assert not (tmp_path / "saida").exists()
