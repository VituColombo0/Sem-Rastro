"""Testes de aceitação propostos para o Sem-Rastro. Usam somente dados sintéticos.

Na raiz do projeto, com o ambiente de desenvolvimento ativo, execute
python -B -m pytest -q -p no:cacheprovider /caminho/test_auditoria_sem_rastro.py

Na revisão be77d4a, dois controles passam e dezoito casos expõem lacunas.
Os testes de API usam o TestClient de FastAPI dentro do processo, sem rede.
Para os testes de API, instale o cliente de testes compatível com a sua
versão de Starlette. O ambiente auditado já o inclui. Nenhum modelo é baixado.
"""

import io
import json
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageOps, PngImagePlugin

from semrastro import cli, detectores
from semrastro.api import app
from semrastro.pipeline import processar
from semrastro.plugins import Resultado
from semrastro.plugins.garantido import Garantido
from semrastro.plugins.regeneracao import Regeneracao


def amostra(formato="PNG", orientada=False):
    img = Image.new("RGB", (64, 32), (0, 0, 0))
    img.paste((240, 80, 20), (0, 0, 32, 16))
    img.paste((80, 210, 180), (32, 0, 64, 32))
    opcoes = {}
    if orientada:
        exif = img.getexif()
        exif[274] = 6
        exif[315] = "Teste"
        opcoes["exif"] = exif
    buf = io.BytesIO()
    img.save(buf, formato, **opcoes)
    return buf.getvalue()


def executar_cli(entrada, saida):
    args = ["semrastro", str(entrada), str(saida), "--etapas", "metadados"]
    with patch.object(sys, "argv", args):
        try:
            return cli.main() or 0
        except SystemExit as erro:
            return erro.code


def requisicao(dados, etapas=None):
    formulario = {"etapas": etapas} if etapas is not None else {}
    with TestClient(app, raise_server_exceptions=False) as cliente:
        return cliente.post(
            "/limpar",
            files={"arquivo": ("imagem.png", dados, "image/png")},
            data=formulario,
        )


def test_controle_png_sem_texto_e_com_pixels_iguais():
    info = PngImagePlugin.PngInfo()
    info.add_text("parameters", "conteúdo de teste")
    b = io.BytesIO()
    orig = Image.open(io.BytesIO(amostra()))
    orig.save(b, "PNG", pnginfo=info)
    img, _ = processar(Image.open(io.BytesIO(b.getvalue())), ["metadados"])
    assert img.tobytes() == orig.tobytes()
    assert "parameters" not in img.info


def test_controle_api_padrao():
    assert requisicao(amostra()).status_code == 200


def test_api_metadados_retorna_json_valido():
    resp = requisicao(amostra(), "metadados")
    assert resp.status_code == 200
    json.dumps(resp.json(), allow_nan=False)


@pytest.mark.parametrize(
    "dados,etapas",
    [
        (amostra(), "inexistente"),
        (b"conteudo sem imagem", "metadados"),
    ],
)
def test_api_erro_do_cliente(dados, etapas):
    assert 400 <= requisicao(dados, etapas).status_code < 500


def test_api_espacos_entre_etapas():
    assert requisicao(amostra(), "metadados, ruido_camera").status_code == 200


def test_cli_grava_json_estrito(tmp_path):
    f = tmp_path / "amostra.png"
    f.write_bytes(amostra())
    destino = tmp_path / "out"
    assert executar_cli(f, destino) == 0
    valor = json.loads((destino / "relatorio.json").read_text(encoding="utf-8"))
    json.dumps(valor, allow_nan=False)


@pytest.mark.parametrize("segundo", ["b/foto.png", "a/foto.jpg"])
def test_cli_sem_colisao_nem_sucesso_parcial_oculto(tmp_path, segundo):
    entrada, saida = tmp_path / "entrada", tmp_path / "saida"
    for nome, cor in [("a/foto.png", "red"), (segundo, "blue")]:
        f = entrada / nome
        f.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), cor).save(f)
    codigo = executar_cli(entrada, saida)
    imagens = list(saida.rglob("*.png"))
    if codigo:
        assert not imagens, "Recusar colisões antes de gravar"
    else:
        assert len(imagens) == 2
        assert len(json.loads((saida / "relatorio.json").read_text())) == 2


def test_cli_preserva_original_na_mesma_pasta(tmp_path):
    f = tmp_path / "original.png"
    original = amostra(orientada=True)
    f.write_bytes(original)
    executar_cli(tmp_path, tmp_path)
    assert f.read_bytes() == original, "O arquivo de origem foi substituído"


@pytest.mark.parametrize("formato", ["JPEG", "PNG", "WEBP"])
def test_orientacao_no_fluxo_padrao(formato):
    f = Image.open(io.BytesIO(amostra(formato, orientada=True)))
    ref = ImageOps.exif_transpose(f)
    nova, _ = processar(f, params={"ruido_camera": {"semente": 4}})
    assert nova.size == ref.size


def test_ssim_com_referencia_orientada():
    f = Image.open(io.BytesIO(amostra("JPEG", orientada=True)))
    nova, rel = processar(f, ["metadados"])
    assert nova.tobytes() == ImageOps.exif_transpose(f).tobytes()
    assert rel["qualidade"]["ssim"] == 1.0


@pytest.mark.parametrize(
    "modo,cor,etapas",
    [
        ("LA", (100, 0), ["metadados"]),
        ("RGBA", (200, 0, 0, 0), None),
    ],
)
def test_preservar_transparencia(modo, cor, etapas):
    imagem = Image.new(modo, (16, 16), cor)
    nova, _ = processar(imagem, etapas)
    assert nova.convert("RGBA").getpixel((0, 0))[3] == 0


def test_verificador_identifica_exif_em_png():
    dados = amostra(orientada=True)
    assert Image.open(io.BytesIO(dados)).getexif()[315] == "Teste"
    assert not detectores.verificar_arquivo(dados)["limpo"]


def test_verificador_nao_aprova_arquivo_vazio():
    assert not detectores.verificar_arquivo(b"")["limpo"]


def test_detector_indisponivel_nao_pode_garantir():
    img = Image.new("RGB", (64, 64))
    with (
        patch.object(detectores, "trustmark", side_effect=ImportError("indisponível")),
        patch.object(Regeneracao, "aplicar", return_value=Resultado(img)),
        patch("semrastro.plugins.garantido.lpips", return_value=0.0),
    ):
        try:
            resultado = Garantido().aplicar(img)
        except ImportError:
            return
        assert resultado.relatorio.get("limpo") is not True


def test_miniatura_sem_ssim_ainda_pode_ser_processada():
    img = Image.new("RGB", (6, 6))
    nova, rel = processar(img, ["metadados"])
    assert nova.size == img.size
    json.dumps(rel, allow_nan=False)
