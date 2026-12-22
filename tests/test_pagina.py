"""O app web em GET / é autocontido e traz os elementos principais."""

import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from semrastro.api import app
from semrastro.pagina import HTML
from semrastro.pipeline import COMPLETO


@pytest.fixture(scope="module")
def pagina():
    r = TestClient(app).get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    return r.text


def test_pagina_inicial(pagina):
    assert "Sem-Rastro" in pagina and "limpar" in pagina
    assert pagina == HTML


def test_entrada_varios_arquivos_e_arrastar(pagina):
    assert re.search(r'<input type="file" id="arquivos"[^>]*multiple', pagina)
    assert '<label class="soltar" id="zona" for="arquivos">' in pagina
    for evento in ("'drop'", "'dragover'", "'paste'"):
        assert evento in pagina


def test_modos_completo_e_rapido(pagina):
    assert "Completo (recomendado): metadados + C2PA + marcas d’água" in pagina
    assert "Rápido: só metadados e C2PA" in pagina
    assert f"completo:'{','.join(COMPLETO)}'" in pagina
    assert "rapido:'metadados'" in pagina


def test_resultado_por_arquivo(pagina):
    for trecho in (
        "Baixar todas (.zip)",
        "Baixar PNG",
        "Baixar relatório",
        "Relatório completo (JSON)",
        "'-limpo.png'",
        "class:'comparador'",
        "type:'range'",
        "proveniencia_original",
        "manifesto remoto (não buscado)",
        "Assinado por ",
        "SSIM",
        "LPIPS",
        "Marcas d’água na saída",
        "<progress",
    ):
        assert trecho in pagina, trecho


def test_zip_proprio_e_token(pagina):
    assert "0x04034b50" in pagina and "0x02014b50" in pagina and "0x06054b50" in pagina
    assert "0xEDB88320" in pagina
    assert "sessionStorage" in pagina and "'Bearer '" in pagina
    assert "fetch('saude'" in pagina and "sem GPU: modo completo fica lento" in pagina


def test_acessivel_e_sem_recurso_externo(pagina):
    assert 'lang="pt-BR"' in pagina
    assert 'aria-live="polite"' in pagina
    assert '<label for="token">' in pagina and "<legend>Modo</legend>" in pagina
    assert ":focus-visible" in pagina and "prefers-color-scheme: light" in pagina
    assert "Uso responsável" in pagina
    assert "https://" not in pagina
    assert "http://" not in pagina.replace("xmlns=%27http://www.w3.org/2000/svg%27", "")
    assert not re.search(r'<(script|link|img|iframe)[^>]+(src|href)="(?!data:)', pagina)
    assert "innerHTML" not in pagina


def test_favicon_sem_404():
    assert TestClient(app).get("/favicon.ico").status_code == 204
