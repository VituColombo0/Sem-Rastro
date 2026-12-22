import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from semrastro.api import app


def test_pagina_inicial():
    r = TestClient(app).get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Sem-Rastro" in r.text and "limpar" in r.text
