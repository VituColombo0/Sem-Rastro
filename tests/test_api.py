"""Testes de validação, acesso e fila com cliente ASGI em memória."""

import base64
import threading
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from semrastro import api, detectores


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.delenv("SEMRASTRO_TOKEN", raising=False)
    with TestClient(api.app, raise_server_exceptions=False) as c:
        yield c


def enviar(cliente, etapas="metadados", **kwargs):
    buf = BytesIO()
    Image.new("RGB", (40, 32), "red").save(buf, "PNG")
    return cliente.post(
        "/limpar",
        files={"arquivo": ("ok.png", buf.getvalue(), "image/png")},
        data={"etapas": etapas},
        **kwargs,
    )


def test_api_mesmos_bytes(cliente):
    with patch.object(
        detectores, "verificar_arquivo", wraps=detectores.verificar_arquivo
    ) as verificar:
        resposta = enviar(cliente)
    assert resposta.status_code == 200
    verificar.assert_called_once()
    assert verificar.call_args.args[0] == base64.b64decode(resposta.json()["imagem_png_base64"])
    assert resposta.json()["relatorio"]["qualidade"]["psnr"] is None
    info = cliente.get("/plugins").json()
    assert info["plugins"]["metadados"]["disponivel"]
    assert info["padrao"] == ["ruido_camera", "metadados"]


@pytest.mark.parametrize("limite", ["MAX_CORPO", "MAX_ARQUIVO", "MAX_PIXELS"])
def test_limites(cliente, monkeypatch, limite):
    monkeypatch.setattr(api, limite, 10)
    assert enviar(cliente).status_code == 413


def test_repeticao_e_etapas_desconhecidas(cliente):
    assert enviar(cliente, "metadados,metadados").status_code == 422
    assert enviar(cliente, "nao_existe").status_code == 422


def test_credencial_e_cota(cliente, monkeypatch):
    monkeypatch.setenv("SEMRASTRO_TOKEN", "teste")
    monkeypatch.setattr(api, "_COTA", [])
    assert enviar(cliente).status_code == 401
    cred = {"authorization": "Bearer teste"}
    assert enviar(cliente, headers=cred).status_code == 200
    api._COTA.extend([api.time.monotonic()] * 30)
    assert enviar(cliente, headers=cred).status_code == 429


def test_indisponibilidade(cliente, completo_simulado):
    with patch.object(detectores, "trustmark", side_effect=ImportError):
        assert enviar(cliente, "verificado").status_code == 503


def test_fila_nao_bloqueia_consultas(cliente, monkeypatch):
    inicio = threading.Event()
    fim = threading.Event()
    processar = api.executar

    def lento(*args):
        inicio.set()
        assert fim.wait(5)
        return processar(*args)

    monkeypatch.setattr(api, "_VAGAS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(api, "executar", lento)
    with ThreadPoolExecutor(max_workers=1) as executor:
        futuro = executor.submit(enviar, cliente)
        try:
            assert inicio.wait(2)
            assert cliente.get("/plugins").status_code == 200
            assert enviar(cliente).status_code == 429
        finally:
            fim.set()
        assert futuro.result().status_code == 200


def test_timeout_preserva_vaga_ate_terminar(cliente, monkeypatch):
    fim = threading.Event()
    processar = api.executar

    def lento(*args):
        fim.wait(3)
        return processar(*args)

    sem = threading.BoundedSemaphore(1)
    monkeypatch.setattr(api, "_VAGAS", sem)
    monkeypatch.setattr(api, "TEMPO_TAREFA", 0.1)
    monkeypatch.setattr(api, "executar", lento)
    try:
        assert enviar(cliente).status_code == 504
        assert enviar(cliente).status_code == 429
    finally:
        fim.set()
        assert sem.acquire(timeout=3)
        sem.release()


def test_multipart_incompleto(cliente):
    r = cliente.post(
        "/limpar",
        content=b"incompleto",
        headers={"content-type": "multipart/form-data; boundary=variavel"},
    )
    assert r.status_code == 400


def test_sinal_persistente_na_api(cliente, completo_simulado):
    with (
        patch.object(detectores, "trustmark", return_value={"trustmark": True}),
        patch("semrastro.plugins.regeneracao.Regeneracao.aplicar") as etapa,
    ):
        from semrastro.plugins import Resultado

        etapa.return_value = Resultado(Image.new("RGB", (40, 32), "blue"))
        resposta = enviar(cliente, "verificado")
    assert resposta.status_code == 200
    assert resposta.json()["relatorio"]["estado"] == "sinal_detectado"


def test_tipo_de_upload_com_sufixo(cliente):
    assert (
        enviar(
            cliente, headers={"Content-Type": "multipart/form-dataXYZ; boundary=demo"}
        ).status_code
        == 415
    )


def test_erro_do_processador_nao_e_upload_invalido(cliente):
    with patch.object(api, "executar", side_effect=OSError("falha interna")):
        resposta = enviar(cliente)
    assert resposta.status_code == 503
    assert "falha interna" not in resposta.text
