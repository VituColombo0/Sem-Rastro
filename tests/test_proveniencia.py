"""Relatório de proveniência lido dos bytes do arquivo original."""

import json
import sys
import zlib
from io import BytesIO
from typing import ClassVar

import c2pa
import pytest
from PIL import Image, PngImagePlugin

from semrastro import cli
from semrastro import detectores as D
from semrastro.pipeline import executar, processar

CHAVES = {
    "c2pa",
    "estado",
    "assinante",
    "gerador",
    "tipo_fonte",
    "gerado_por_ia",
    "metadados",
    "software",
}
IPTC = "http://cv.iptc.org/newscodes/digitalsourcetype/"
MARCA = b"MANIFESTO-SIMULADO"

# Formato do JSON que o c2pa-python devolve para as imagens reais da OpenAI e do Google.
ARMAZEM_OPENAI = {
    "active_manifest": "urn:c2pa:ativo",
    "manifests": {
        "urn:c2pa:ativo": {
            "claim_generator_info": [
                {"name": "OpenAI Media Service API", "org.contentauth.c2pa_rs": "0.79.2"}
            ],
            "signature_info": {
                "alg": "Es256",
                "common_name": "OpenAI Media Service",
                "issuer": "OpenAI OpCo, LLC",
            },
            "assertions": [
                {
                    "label": "c2pa.actions.v2",
                    "data": {
                        "actions": [
                            {
                                "action": "c2pa.created",
                                "digitalSourceType": IPTC + "trainedAlgorithmicMedia",
                                "softwareAgent": {"name": "ChatGPT"},
                            },
                            {"action": "c2pa.converted"},
                        ]
                    },
                }
            ],
        }
    },
    "validation_state": "Valid",
}
ARMAZEM_GOOGLE = {
    "active_manifest": "urn:c2pa:google",
    "manifests": {
        "urn:c2pa:google": {
            "claim_generator_info": [{"name": "Google C2PA Core Generator Library"}],
            "signature_info": {"issuer": "Google LLC"},
            "assertions": [
                {
                    "label": "c2pa.actions.v2",
                    "data": {
                        "actions": [
                            {"action": "c2pa.opened", "description": "Opened by Google"},
                            {
                                "action": "c2pa.transcoded",
                                "digitalSourceType": IPTC + "algorithmicallyEnhanced",
                            },
                        ]
                    },
                }
            ],
        }
    },
}


class LeitorSimulado:
    """Substitui c2pa.Reader: só "acha" manifesto nos bytes que têm a marca."""

    armazem = ARMAZEM_OPENAI
    chamadas: ClassVar[list] = []

    def __init__(self, mime, fluxo, context=None):
        LeitorSimulado.chamadas.append(mime)
        if MARCA not in fluxo.read():
            raise c2pa.C2paError.ManifestNotFound("sem manifesto")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def json(self):
        return json.dumps(self.armazem)


@pytest.fixture
def leitor(monkeypatch):
    LeitorSimulado.armazem = ARMAZEM_OPENAI
    LeitorSimulado.chamadas = []
    monkeypatch.setattr(c2pa, "Reader", LeitorSimulado)
    return LeitorSimulado


def png(textos=None, itxt=None, tamanho=(16, 12)):
    info = PngImagePlugin.PngInfo()
    for chave, valor in (textos or {}).items():
        info.add_text(chave, valor)
    for chave, valor in (itxt or {}).items():
        info.add_itxt(chave, valor, zip=True)
    b = BytesIO()
    Image.new("RGB", tamanho, (90, 120, 150)).save(b, "PNG", pnginfo=info)
    return b.getvalue()


def jpeg_com_software(software="Editor de Teste 2.1"):
    exif = Image.Exif()
    exif[305] = software
    b = BytesIO()
    Image.new("RGB", (16, 12), (10, 200, 30)).save(b, "JPEG", exif=exif.tobytes())
    return b.getvalue()


def xmp(tipo="trainedAlgorithmicMedia", ferramenta="Gerador &amp; Cia"):
    return (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description '
        f'xmp:CreatorTool="{ferramenta}" '
        f'Iptc4xmpExt:DigitalSourceType="{IPTC}{tipo}"/></rdf:RDF></x:xmpmeta>'
    )


def test_png_com_parametros_do_stable_diffusion():
    dados = png({"parameters": "a cat, Steps: 20, Sampler: Euler a", "Software": "AUTOMATIC1111"})
    r = D.proveniencia(dados)
    assert set(r) == CHAVES
    assert r["c2pa"] is False and r["estado"] == "nao_detectado"
    assert r["metadados"] == ["Software", "parameters"]
    assert r["software"] == "AUTOMATIC1111"
    assert r["tipo_fonte"] is None and r["gerado_por_ia"] is None
    assert r["assinante"] is None and r["gerador"] is None


def test_png_com_xmp_comprimido_indica_ia():
    dados = png({"parameters": "x"}, {"XML:com.adobe.xmp": xmp()})
    r = D.proveniencia(dados)
    assert r["metadados"] == ["parameters", "xmp"]
    assert r["tipo_fonte"] == "trainedAlgorithmicMedia"
    assert r["gerado_por_ia"] is True
    assert r["software"] == "Gerador & Cia"


def test_png_com_exif_e_icc_depois_dos_pixels():
    b = BytesIO()
    exif = Image.Exif()
    exif[305] = "Pintor"
    perfil = b"\x00" * 128
    Image.new("RGB", (8, 8)).save(b, "PNG", exif=exif.tobytes(), icc_profile=perfil)
    r = D.proveniencia(b.getvalue())
    assert {"exif", "icc"} <= set(r["metadados"])
    assert r["software"] == "Pintor"


def test_jpeg_com_exif_software():
    r = D.proveniencia(jpeg_com_software())
    assert r["metadados"] == ["exif"]
    assert r["software"] == "Editor de Teste 2.1"
    assert r["estado"] == "nao_detectado"


def test_jpeg_com_xmp_iptc_icc_e_comentario():
    b = BytesIO()
    Image.new("RGB", (16, 12)).save(
        b, "JPEG", xmp=xmp("digitalCapture", "Câmera").encode(), comment=b"oi"
    )
    dados = b.getvalue()
    # Insere APP13 (IPTC) e APP2 (ICC) logo depois do SOI.
    iptc = b"Photoshop 3.0\x008BIM\x04\x04\x00\x00\x00\x00\x00\x04\x1c\x02\x00\x00"
    icc = b"ICC_PROFILE\x00\x01\x01" + b"\x00" * 16
    extra = b"".join(
        b"\xff" + bytes([m]) + (len(c) + 2).to_bytes(2, "big") + c
        for m, c in ((0xED, iptc), (0xE2, icc))
    )
    r = D.proveniencia(dados[:2] + extra + dados[2:])
    assert r["metadados"] == ["comentario", "icc", "iptc", "xmp"]
    assert r["tipo_fonte"] == "digitalCapture"
    assert r["gerado_por_ia"] is False
    assert r["software"] == "Câmera"


def test_webp_tiff_e_bmp():
    b = BytesIO()
    Image.new("RGB", (8, 8)).save(b, "WEBP", xmp=xmp("compositeSynthetic").encode())
    r = D.proveniencia(b.getvalue())
    assert r["metadados"] == ["xmp"] and r["gerado_por_ia"] is True

    b = BytesIO()
    Image.new("RGB", (8, 8)).save(b, "TIFF", tiffinfo={305: "Digitalizador"})
    r = D.proveniencia(b.getvalue())
    assert "exif" in r["metadados"] and r["software"] == "Digitalizador"

    b = BytesIO()
    Image.new("RGB", (8, 8)).save(b, "BMP")
    r = D.proveniencia(b.getvalue())
    assert r["estado"] == "nao_detectado" and r["c2pa"] is False and r["metadados"] == []


def test_detectar_mime():
    assert D.detectar_mime(png()) == "image/png"
    assert D.detectar_mime(jpeg_com_software()) == "image/jpeg"
    assert D.detectar_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert D.detectar_mime(b"II*\x00rest") == "image/tiff"
    assert D.detectar_mime(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic") == "image/heic"
    assert D.detectar_mime(b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00mif1avif") == "image/avif"
    assert D.detectar_mime(b"lixo") is None


def test_manifesto_openai_simulado(leitor):
    dados = png({"marca": MARCA.decode()})
    r = D.proveniencia(dados)
    assert set(r) == CHAVES
    assert r["c2pa"] is True and r["estado"] == "detectado"
    assert r["assinante"] == "OpenAI OpCo, LLC"
    assert r["gerador"] == "OpenAI Media Service API"
    assert r["tipo_fonte"] == "trainedAlgorithmicMedia"
    assert r["gerado_por_ia"] is True
    assert r["metadados"] == ["c2pa", "marca"]
    assert leitor.chamadas == ["image/png"]


def test_manifesto_google_simulado(leitor):
    leitor.armazem = ARMAZEM_GOOGLE
    dados = jpeg_com_software("Picasa")
    dados = dados[:2] + b"\xff\xfe" + (len(MARCA) + 2).to_bytes(2, "big") + MARCA + dados[2:]
    r = D.proveniencia(dados, "image/jpg")
    assert leitor.chamadas == ["image/jpeg"]
    assert r["assinante"] == "Google LLC"
    assert r["gerador"] == "Google C2PA Core Generator Library"
    assert r["tipo_fonte"] == "algorithmicallyEnhanced"
    assert r["gerado_por_ia"] is True
    assert r["software"] == "Picasa"
    assert r["metadados"] == ["c2pa", "comentario", "exif"]


def test_claim_generator_e_ingrediente(leitor):
    leitor.armazem = {
        "active_manifest": "a",
        "manifests": {
            "a": {"claim_generator": "Editor/1.0 c2pa-rs/0.16", "assertions": []},
            "b": {
                "assertions": [
                    {"data": {"actions": [{"digitalSourceType": IPTC + "digitalCapture"}]}},
                    {"data": {"digitalSourceType": IPTC + "trainedAlgorithmicMedia"}},
                ]
            },
        },
    }
    r = D.proveniencia(png({"m": MARCA.decode()}))
    assert r["gerador"] == "Editor/1.0 c2pa-rs/0.16"
    assert r["assinante"] is None
    # Sem declaração no manifesto ativo, vale o ingrediente; o indício de IA tem prioridade.
    assert r["tipo_fonte"] == "trainedAlgorithmicMedia"


def test_json_do_manifesto_estranho_nao_quebra(leitor):
    for armazem in (None, [], {"manifests": []}, {"active_manifest": 3, "manifests": {}}):
        leitor.armazem = armazem
        r = D.proveniencia(png({"m": MARCA.decode()}))
        assert r["estado"] == "detectado"
        assert r["assinante"] is None and r["tipo_fonte"] is None


def test_tipo_desconhecido_nao_decide():
    dados = png(itxt={"XML:com.adobe.xmp": xmp("tipoInventado")})
    r = D.proveniencia(dados)
    assert r["tipo_fonte"] == "tipoInventado" and r["gerado_por_ia"] is None


@pytest.mark.parametrize(
    "dados",
    [
        b"",
        b"lixo",
        b"\x89PNG\r\n\x1a\n" + b"\xff" * 40,
        b"\xff\xd8\xff\xe1\xff\xff",
        b"RIFF\x00\x00\x00\x00WEBP",
        None,
    ],
)
def test_arquivo_corrompido_nunca_lanca(dados):
    r = D.proveniencia(dados)
    assert set(r) == CHAVES
    assert r["estado"] in {"erro", "invalido", "nao_detectado"}
    assert r["c2pa"] is not True


def test_lixo_sem_formato_e_erro():
    r = D.proveniencia(b"isto nao e uma imagem")
    assert r["estado"] == "erro" and r["c2pa"] is None and r["metadados"] == []


def test_png_truncado_ainda_lista_blocos():
    dados = png({"parameters": "x"})
    r = D.proveniencia(dados[: len(dados) // 2])
    assert "parameters" in r["metadados"]


def test_falha_do_leitor_e_erro(monkeypatch):
    def falha(*args, **kwargs):
        raise OSError("erro controlado")

    monkeypatch.setattr(c2pa, "Reader", falha)
    r = D.proveniencia(png({"parameters": "x"}))
    assert r["estado"] == "erro" and r["c2pa"] is None
    assert r["metadados"] == ["parameters"]
    assert D.c2pa_bytes(png())["estado"] == "erro"


def test_c2pa_bytes_continua_compativel():
    assert D.c2pa_bytes(png(), "image/png") == {"c2pa": False, "estado": "nao_detectado"}


def test_pipeline_inclui_proveniencia_so_com_bytes():
    dados = png({"parameters": "a cat"})
    with Image.open(BytesIO(dados)) as img:
        sem = executar(img, "metadados").relatorio
    assert "proveniencia_original" not in sem
    with Image.open(BytesIO(dados)) as img:
        com = executar(img, "metadados", dados_originais=dados).relatorio
    assert com["proveniencia_original"]["metadados"] == ["parameters"]
    assert com["arquivo_final"]["limpo"]
    with Image.open(BytesIO(dados)) as img:
        _, rel = processar(img, ["metadados"], dados_originais=dados)
    assert rel["proveniencia_original"]["estado"] == "nao_detectado"


def test_linha_c2pa():
    final = {"arquivo_final": {"c2pa": {"estado": "nao_detectado"}}}
    base = dict.fromkeys(CHAVES)
    assert cli.linha_c2pa({}) is None
    prov = {**base, "estado": "detectado", "assinante": "OpenAI OpCo, LLC"}
    prov["tipo_fonte"] = "trainedAlgorithmicMedia"
    assert (
        cli.linha_c2pa({**final, "proveniencia_original": prov})
        == "C2PA original: OpenAI OpCo, LLC (trainedAlgorithmicMedia) -> removido"
    )
    prov = {**base, "estado": "detectado"}
    assert cli.linha_c2pa({**final, "proveniencia_original": prov}) == (
        "C2PA original: assinante desconhecido -> removido"
    )
    for estado, texto in (
        ("nao_detectado", "C2PA original: ausente"),
        ("erro", "C2PA original: não foi possível ler"),
        ("invalido", "C2PA original: manifesto inválido -> removido"),
    ):
        assert cli.linha_c2pa({**final, "proveniencia_original": {**base, "estado": estado}}) == (
            texto
        )


def test_cli_imprime_e_grava_proveniencia(tmp_path, monkeypatch, capsys, leitor):
    entrada = tmp_path / "entrada"
    entrada.mkdir()
    (entrada / "ia.png").write_bytes(png({"marca": MARCA.decode()}, tamanho=(32, 24)))
    (entrada / "foto.jpg").write_bytes(jpeg_com_software())
    saida = tmp_path / "saida"
    monkeypatch.setattr(sys, "argv", ["semrastro", str(entrada), str(saida)])
    assert cli.main() == 0
    texto = capsys.readouterr().out
    assert "C2PA original: OpenAI OpCo, LLC (trainedAlgorithmicMedia) -> removido" in texto
    assert "C2PA original: ausente" in texto
    assert "| estrutura PNG validada |" in texto
    rel = json.loads((saida / "relatorio.json").read_text())
    assert rel["ia.png"]["proveniencia_original"]["gerado_por_ia"] is True
    assert rel["foto.jpg"]["proveniencia_original"]["software"] == "Editor de Teste 2.1"
    # A saída limpa não carrega o manifesto nem os blocos do original.
    final = (saida / "ia.png").read_bytes()
    assert MARCA not in final
    assert D.proveniencia(final)["metadados"] == []


def test_texto_longo_e_controle_sao_limitados(leitor):
    leitor.armazem = {
        "active_manifest": "a",
        "manifests": {"a": {"signature_info": {"issuer": "X\x00\x1b[31m" + "y" * 500}}},
    }
    r = D.proveniencia(png({"m": MARCA.decode()}))
    assert len(r["assinante"]) <= 200 and "\x1b" not in r["assinante"]


def test_zlib_bomba_em_itxt_nao_explode():
    bomba = zlib.compress(b"A" * (8 * 1024**2))
    corpo = b"XML:com.adobe.xmp\x00\x01\x00\x00\x00" + bomba
    bloco = (
        len(corpo).to_bytes(4, "big")
        + b"iTXt"
        + corpo
        + zlib.crc32(b"iTXt" + corpo).to_bytes(4, "big")
    )
    dados = png()
    dados = dados[:33] + bloco + dados[33:]
    r = D.proveniencia(dados)
    assert "xmp" in r["metadados"] and r["tipo_fonte"] is None


def test_muitos_blocos_comprimidos_respeitam_orcamento_total():
    import tracemalloc

    # Cada iTXt tem ~4 KB e infla para quase 4 MB: sem orçamento por arquivo, 30
    # blocos somavam 120 MB na memória (e um upload de 12 MB passava de 20 GB).
    comp = zlib.compress(b"A" * (4 * 1024**2 - 100), 9)
    corpo = b"XML:com.adobe.xmp\x00\x01\x00\x00\x00" + comp
    bloco = (
        len(corpo).to_bytes(4, "big")
        + b"iTXt"
        + corpo
        + zlib.crc32(b"iTXt" + corpo).to_bytes(4, "big")
    )
    dados = png()
    dados = dados[:33] + bloco * 30 + dados[33:]
    tracemalloc.start()
    try:
        r = D.proveniencia(dados)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert r["estado"] == "nao_detectado" and r["metadados"] == ["xmp"]
    assert pico < 40 * 1024**2


def test_formato_fora_da_lista_nao_e_aberto():
    b = BytesIO()
    Image.new("RGB", (8, 8)).save(b, "PCX")
    r = D.proveniencia(b.getvalue())
    assert r["estado"] == "erro" and r["metadados"] == []
