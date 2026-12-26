"""Regressões do núcleo de imagens: semente secreta, cobertura da dessincronização,
contêineres multi-imagem, limites de entrada, ICC, CRC e transparência."""

import io
import json
import struct
import zlib
from unittest.mock import patch

import numpy as np
import pillow_heif
import pytest
from fastapi import HTTPException
from PIL import Image, ImageCms

from semrastro import api
from semrastro import detectores as D
from semrastro.imagens import LimiteImagem, validar
from semrastro.pipeline import CEGO, executar
from semrastro.plugins import dessincronizar
from semrastro.plugins.dessincronizar import Dessincronizar
from semrastro.plugins.garantido import Cego
from semrastro.plugins.regeneracao import Regeneracao
from semrastro.plugins.ruido_camera import RuidoCamera


def _textura(seed, lado=512):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (lado // 16, lado // 16, 3), dtype=np.uint8)
    return Image.fromarray(base).resize((lado, lado), Image.BICUBIC)


def _passa_alta(a):
    """Imagem menos a média 3x3 dos vizinhos (bordas replicadas)."""
    a = a.astype(np.float64)
    p = np.pad(a, ((1, 1), (1, 1), (0, 0)), mode="edge")
    media = sum(p[i : i + a.shape[0], j : j + a.shape[1]] for i in range(3) for j in range(3)) / 9
    return a - media


def _corr(x, y):
    return float(np.corrcoef(x.ravel(), y.ravel())[0, 1])


# Semente do ruido_camera e da regeneração (nucleo-01)


def test_padrao_nao_deixa_ruido_reconhecivel():
    """Com semente fixa, o ruído era o mesmo em toda imagem do mesmo tamanho e
    qualquer um podia correlacioná-lo com a saída para provar a lavagem."""
    publico = np.random.default_rng(0).standard_normal((512, 512, 3), dtype=np.float32)
    residuos = []
    for seed in (1, 2):
        entrada = _textura(seed)
        saida = executar(entrada)
        assert saida.relatorio["etapas"][0]["semente"] is None
        assert _corr(_passa_alta(np.asarray(saida.imagem)), _passa_alta(publico)) < 0.02
        residuos.append(
            np.asarray(saida.imagem, dtype=np.float64) - np.asarray(entrada, dtype=np.float64)
        )
    assert abs(_corr(*residuos)) < 0.05


def test_semente_explicita_reproduz_e_fica_registrada():
    img = _textura(3, 128)
    fixa = {"ruido_camera": {"semente": 7}}
    a, b = executar(img, None, fixa), executar(img, None, fixa)
    assert a.png == b.png
    assert a.relatorio["etapas"][0]["semente"] == 7
    assert executar(img).png != executar(img).png


def test_padroes_de_semente_sao_sorteados():
    assert RuidoCamera.parametros["semente"] is None
    assert Regeneracao.parametros["semente"] is None
    assert Cego.parametros["semente"] is None
    assert Regeneracao(semente=11).params["semente"] == 11
    for invalida in (-1, 2.5, "3", 2**63):
        with pytest.raises(ValueError):
            RuidoCamera(semente=invalida)


def test_cego_nao_registra_semente_sorteada(completo_simulado):
    with patch.object(D, "trustmark", return_value={"trustmark": False}):
        saida = executar(Image.new("RGB", (64, 64), (90, 90, 90)), CEGO)
    etapa = saida.relatorio["etapas"][0]
    assert etapa["parametros"]["semente"] is None
    assert etapa["parametros"] == Cego.parametros  # contrato conferido pela bateria pareada


def test_regeneracao_sorteia_gerador_sem_semente(monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("diffusers")
    from semrastro.plugins import regeneracao

    sementes = []

    class Pipe:
        device = torch.device("cpu")
        vae = None

        def __call__(self, *, image, generator, **_):
            sementes.append(generator.initial_seed())
            return type("Saida", (), {"images": [image]})()

    monkeypatch.setattr(
        regeneracao, "_PIPE", {(regeneracao.MODELO_BASE, regeneracao.REVISAO_BASE): Pipe()}
    )
    img = Image.new("RGB", (64, 64))
    rel = [Regeneracao().aplicar(img).relatorio for _ in range(2)]
    Regeneracao(semente=5).aplicar(img)
    assert sementes[0] != sementes[1] and 0 not in sementes[:2]
    assert sementes[2] == 5
    assert all(r["semente"] is None for r in rel)


# Dessincronização sem cantos preenchidos (nucleo-02) e semente explícita (nucleo-05)


@pytest.mark.parametrize(
    "tamanho", [(1920, 1080), (1080, 2400), (3000, 1000), (1000, 3000), (4000, 200)]
)
@pytest.mark.parametrize("modo", ["RGB", "RGBA"])
def test_dessincronizar_cobre_os_cantos(tamanho, modo):
    cor = (200, 200, 200, 255)[: len(modo)]
    img = Image.new(modo, tamanho, cor)
    for semente in range(6):
        saida = Dessincronizar(semente=semente).aplicar(img)
        a = np.asarray(saida.imagem)
        assert saida.relatorio["aplicada"] and saida.relatorio["pixels_preenchidos"] == 0
        for canto in (a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]):
            assert tuple(canto) == cor
        assert a.min() == 200


def test_cobertura_no_pipeline_e_qualidade_honesta():
    saida = executar(
        Image.new("RGB", (3000, 1000), (200, 200, 200)), ["dessincronizar", "metadados"]
    )
    assert saida.relatorio["referencia"]["pixels_preenchidos"] == 0
    assert np.asarray(saida.imagem).min() == 200
    assert saida.relatorio["estado"] == "ok"


def test_preenchimento_reprova_mesmo_com_ssim_1(monkeypatch):
    """A referência vira a imagem girada; cantos pretos não podem passar como 'ok'."""
    monkeypatch.setattr(dessincronizar, "zoom_minimo", lambda *a: 1.0)
    saida = executar(
        Image.new("RGB", (4000, 500), (200, 200, 200)), ["dessincronizar", "metadados"]
    )
    rel = saida.relatorio
    assert rel["referencia"]["pixels_preenchidos"] > 0
    assert rel["qualidade"]["ssim"] == 1.0
    assert rel["qualidade"]["atingiu_meta"] is False
    assert rel["estado"] == "qualidade_abaixo_meta"


def test_semente_do_dessincronizar_aceita_inteiro():
    img = _textura(4, 256)
    a = Dessincronizar(semente=5).aplicar(img).imagem
    assert a.tobytes() == Dessincronizar(semente=5).aplicar(img).imagem.tobytes()
    assert a.tobytes() != Dessincronizar(semente=6).aplicar(img).imagem.tobytes()
    for invalida in ("5", 5.0, -1, True):
        with pytest.raises(ValueError):
            Dessincronizar(semente=invalida)


# MPO e HEIF com mais de uma imagem, HEIF de 10 bits (nucleo-04)


def _mpo(cor=(10, 120, 30)):
    x = io.BytesIO()
    Image.new("RGB", (200, 150), cor).save(
        x, "MPO", save_all=True, append_images=[Image.new("RGB", (100, 75), (250, 0, 0))]
    )
    return x.getvalue()


def test_mpo_usa_so_a_imagem_principal():
    dados = _mpo()
    assert b"MPF" in dados
    with Image.open(io.BytesIO(dados)) as img:
        assert img.format == "MPO"
        img.seek(1)  # mesmo posicionado numa secundária, a saída é a principal
        saida = executar(img, ["metadados"])
    assert saida.imagem.size == (200, 150)
    assert saida.relatorio["referencia"]["imagens_secundarias_descartadas"] == 1
    assert saida.relatorio["arquivo_final"]["limpo"]
    r, g, b = saida.imagem.getpixel((100, 75))
    assert abs(r - 10) < 6 and abs(g - 120) < 6 and abs(b - 30) < 6
    assert b"MPF" not in saida.png


def test_mpo_pela_api():
    resposta = api._processar(_mpo(), "metadados", None)
    rel = json.loads(resposta.body)["relatorio"]
    assert rel["referencia"]["imagens_secundarias_descartadas"] == 1


def test_heif_multi_imagem_usa_a_principal():
    h = pillow_heif.from_pillow(Image.new("RGB", (64, 48), (200, 0, 0)))
    h.add_from_pillow(Image.new("RGB", (96, 72), (0, 200, 0)))
    b = io.BytesIO()
    h.save(b, quality=90, primary_index=1)
    with Image.open(b) as img:
        img.seek(0)
        saida = executar(img, ["metadados"])
    assert saida.imagem.size == (96, 72)
    assert saida.relatorio["referencia"]["imagens_secundarias_descartadas"] == 1
    r, g, _ = saida.imagem.getpixel((10, 10))
    assert g > 150 and r < 50


def test_heif_10_bits_entregue_em_8_bits():
    a = np.full((48, 64, 3), 40000, np.uint16)
    hf = pillow_heif.from_bytes(mode="RGB;16", size=(64, 48), data=a.tobytes())
    b = io.BytesIO()
    hf.save(b, quality=-1)
    with Image.open(b) as img:
        assert img.mode == "RGB" and img.info["bit_depth"] == 10
        saida = executar(img, ["metadados"])
    assert saida.relatorio["referencia"]["bits_originais"] == 10
    assert saida.imagem.mode == "RGB"


@pytest.mark.parametrize("formato", ["GIF", "WEBP", "PNG"])
def test_animacao_continua_recusada(formato):
    b = io.BytesIO()
    Image.new("RGB", (16, 16), "red").save(
        b, formato, save_all=True, append_images=[Image.new("RGB", (16, 16), "blue")], duration=50
    )
    with Image.open(b) as img, pytest.raises(ValueError, match="animadas"):
        validar(img)


# HEIC malformado na API (nucleo-06)


def test_heic_malformado_e_erro_do_cliente(monkeypatch):
    b = io.BytesIO()
    Image.new("RGB", (64, 48)).save(b, "HEIF")

    def falha(self):
        raise RuntimeError("Memory allocation error: Security limit exceeded")

    monkeypatch.setattr(pillow_heif.as_plugin._LibHeifImageFile, "load", falha)
    with pytest.raises(HTTPException) as erro:
        api._processar(b.getvalue(), "metadados", None)
    assert erro.value.status_code == 422


# Limites de entrada na fronteira (testes-limites-fronteira)


def _bloco(tipo, dados):
    return (
        struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados))
    )


def _png_declarado(largura, altura, bits=8, tipo=2):
    """Só o cabeçalho: validar não decodifica, então nada é alocado."""
    ihdr = struct.pack(">IIBBBBB", largura, altura, bits, tipo, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _bloco(b"IHDR", ihdr)
        + _bloco(b"IDAT", zlib.compress(b""))
        + _bloco(b"IEND", b"")
    )


@pytest.mark.parametrize(
    ("largura", "altura", "aceita"),
    [
        (16384, 1, True),
        (16385, 1, False),
        (1, 16385, False),
        (6000, 4000, True),  # exatamente 24 milhões
        (4899, 4899, False),  # 24.000.201
    ],
)
def test_limites_de_lado_e_pixels(largura, altura, aceita):
    with Image.open(io.BytesIO(_png_declarado(largura, altura))) as img:
        assert img.size == (largura, altura)
        if aceita:
            validar(img)
        else:
            with pytest.raises(LimiteImagem):
                validar(img)


@pytest.mark.parametrize("tipo", [2, 6])  # RGB e RGBA
def test_png_colorido_de_16_bits_recusado(tipo):
    with Image.open(io.BytesIO(_png_declarado(8, 8, bits=16, tipo=tipo))) as img:
        with pytest.raises(ValueError, match="acima de 8 bits") as erro:
            validar(img)
    assert not isinstance(erro.value, LimiteImagem)


def test_cinza_de_16_bits_continua_aceito():
    with Image.open(io.BytesIO(_png_declarado(8, 8, bits=16, tipo=0))) as img:
        validar(img)


# Conversão de perfil ICC de verdade (testes-icc-nao-srgb)


def _s15(v):
    return struct.pack(">i", round(v * 65536))


def _perfil_adobe_rgb():
    """Perfil matriz/curva ICC v2 com primárias Adobe RGB (1998) adaptadas a D50."""
    d50 = (0.9642, 1.0, 0.8249)

    def xyz(v):
        return b"XYZ \0\0\0\0" + b"".join(_s15(c) for c in v)

    curva = b"curv\0\0\0\0" + struct.pack(">IH", 1, 563) + b"\0\0"  # gama 2,2
    texto = b"Adobe RGB de teste\0"
    desc = b"desc\0\0\0\0" + struct.pack(">I", len(texto)) + texto + b"\0" * (8 + 3 + 67)
    etiquetas = [
        (b"desc", desc),
        (b"cprt", b"text\0\0\0\0dominio publico\0"),
        (b"wtpt", xyz(d50)),
        (b"rXYZ", xyz((0.60974, 0.31111, 0.01947))),
        (b"gXYZ", xyz((0.20528, 0.62567, 0.06087))),
        (b"bXYZ", xyz((0.14919, 0.06322, 0.74457))),
        (b"rTRC", curva),
        (b"gTRC", curva),
        (b"bTRC", curva),
    ]
    tabela, corpo = b"", b""
    inicio = 128 + 4 + 12 * len(etiquetas)
    for nome, dados in etiquetas:
        dados += b"\0" * (-len(dados) % 4)
        tabela += nome + struct.pack(">II", inicio + len(corpo), len(dados))
        corpo += dados
    tamanho = inicio + len(corpo)
    cabecalho = (
        struct.pack(">I", tamanho)
        + b"\0" * 4
        + struct.pack(">I", 0x02100000)
        + b"mntrRGB XYZ "
        + b"\0" * 12
        + b"acsp"
        + b"\0" * 24
        + b"\0" * 4
        + b"".join(_s15(c) for c in d50)
        + b"\0" * 48
    )
    assert len(cabecalho) == 128
    return cabecalho + struct.pack(">I", len(etiquetas)) + tabela + corpo


@pytest.mark.parametrize("modo", ["RGB", "RGBA"])
def test_perfil_adobe_rgb_convertido_para_srgb(modo):
    perfil = _perfil_adobe_rgb()
    assert ImageCms.getProfileName(ImageCms.ImageCmsProfile(io.BytesIO(perfil))).strip()
    img = Image.new(modo, (16, 12), (200, 60, 40, 128)[: len(modo)])
    img.info["icc_profile"] = perfil
    saida = executar(img, "metadados")
    pixel = saida.imagem.getpixel((3, 3))
    # Referência: conversão do a98.icc do Ghostscript, (200, 60, 40) -> (231, 57, 34).
    for obtido, esperado in zip(pixel[:3], (231, 57, 34), strict=True):
        assert abs(obtido - esperado) <= 3
    if modo == "RGBA":
        assert pixel[3] == 128
    assert saida.relatorio["referencia"]["perfil_convertido"]
    with Image.open(io.BytesIO(saida.png)) as png:
        assert "icc_profile" not in png.info


# CRC dos blocos do PNG de saída (testes-crc-verificador)


@pytest.mark.parametrize("bloco", [b"IHDR", b"IDAT", b"IEND"])
def test_crc_corrompido_e_invalido(bloco):
    png = executar(Image.new("RGB", (16, 24), (30, 60, 90)), "metadados").png
    assert D.verificar_arquivo(png)["limpo"]
    inicio = png.index(bloco) - 4
    n = int.from_bytes(png[inicio : inicio + 4], "big")
    crc = inicio + 8 + n + 3  # último byte do CRC, sem tocar nos dados
    corrompido = png[:crc] + bytes([png[crc] ^ 0x01]) + png[crc + 1 :]
    resultado = D.verificar_arquivo(corrompido)
    assert resultado["estado"] == "invalido" and not resultado["limpo"]


# Meta de LPIPS informada pelo usuário (testes-meta-lpips-param)


@pytest.mark.parametrize(("maximo", "atinge"), [(0.01, False), (0.05, True)])
def test_lpips_maximo_personalizado(maximo, atinge, completo_simulado):
    with patch.object(D, "trustmark", return_value={"trustmark": False}):
        saida = executar(
            Image.new("RGB", (64, 64), (90, 90, 90)), CEGO, {"cego": {"lpips_maximo": maximo}}
        )
    q = saida.relatorio["qualidade"]
    assert q["lpips"] == 0.02
    assert q["meta_lpips"] == maximo
    assert q["atingiu_meta"] is atinge


# Transparência e cinza


@pytest.mark.parametrize("etapas", ["metadados", "ruido_camera"])
@pytest.mark.parametrize("modo", ["RGBA", "LA"])
def test_cor_sob_alfa_zero_nao_sobrevive(etapas, modo):
    """Conteúdo deixado sob áreas transparentes por uma edição não vai para a saída."""
    rng = np.random.default_rng(9)
    canais = 3 if modo == "RGBA" else 1
    cor = rng.integers(100, 256, (48, 64, canais), dtype=np.uint8)
    alfa = np.full((48, 64, 1), 255, np.uint8)
    alfa[:, :32] = 0
    img = Image.fromarray(np.concatenate([cor, alfa], axis=2))
    assert img.mode == modo
    saida = np.asarray(executar(img, etapas).imagem)
    escondida = saida[:, :28, :-1]  # longe da borda, onde a recompressão mistura vizinhos
    assert (saida[..., -1] == alfa[..., 0]).all()
    if etapas == "metadados":
        assert not escondida.any()
        np.testing.assert_array_equal(saida[:, 32:, :-1], cor[:, 32:])
    else:
        assert escondida.mean() < 10


@pytest.mark.parametrize("modo", ["L", "LA"])
def test_cinza_continua_cinza_com_ruido(modo):
    img = Image.new(modo, (40, 30), (120, 255)[: len(modo)] if modo == "LA" else 120)
    saida = executar(img, "ruido_camera")
    assert saida.imagem.mode == modo
    with Image.open(io.BytesIO(saida.png)) as png:
        assert png.mode == modo
