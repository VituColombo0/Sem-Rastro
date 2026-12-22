"""GET /saude, compatibilidade com dados_originais e C2PA da entrada."""

from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from semrastro import api
from semrastro.pipeline import COMPLETO


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.delenv("SEMRASTRO_TOKEN", raising=False)
    with TestClient(api.app, raise_server_exceptions=False) as c:
        yield c


def _png():
    buf = BytesIO()
    Image.new("RGB", (40, 32), "red").save(buf, "PNG")
    return buf.getvalue()


def _enviar(cliente, dados, etapas="metadados", nome="ok.png", tipo="image/png"):
    return cliente.post("/limpar", files={"arquivo": (nome, dados, tipo)}, data={"etapas": etapas})


@pytest.mark.parametrize("gpu", [True, False])
def test_saude(cliente, monkeypatch, gpu):
    monkeypatch.setattr(api, "_gpu", lambda: gpu)
    r = cliente.get("/saude")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True and d["gpu"] is gpu
    assert d["versao"] == api.VERSAO == api.app.version
    assert "metadados" in d["etapas_disponiveis"]
    assert d["modos"] == {"completo": list(COMPLETO), "rapido": ["metadados"]}
    assert d["limites"]["arquivo_bytes"] == api.MAX_ARQUIVO
    assert d["limites"]["pixels"] == api.MAX_PIXELS


def test_saude_gpu_e_booleano():
    assert isinstance(api._gpu(), bool)


def test_passa_bytes_originais_quando_aceito(cliente, monkeypatch):
    recebidos = []
    original = api.executar

    def com_originais(img, etapas=None, params=None, dados_originais=None):
        recebidos.append(dados_originais)
        return original(img, etapas, params)

    monkeypatch.setattr(api, "executar", com_originais)
    dados = _png()
    r = _enviar(cliente, dados)
    assert r.status_code == 200
    assert recebidos == [dados]


def test_sem_parametro_continua_compativel(cliente, monkeypatch):
    chamadas = []
    original = api.executar

    def antigo(img, etapas=None, params=None):
        chamadas.append(etapas)
        return original(img, etapas, params)

    monkeypatch.setattr(api, "executar", antigo)
    assert _enviar(cliente, _png()).status_code == 200
    assert chamadas == ["metadados"]


def test_c2pa_da_entrada_no_relatorio(cliente):
    rel = _enviar(cliente, _png()).json()["relatorio"]
    assert rel["c2pa_entrada"]["c2pa"] is False
    assert rel["c2pa_entrada"]["estado"] == "nao_detectado"


def test_proveniencia_do_pipeline_e_preservada(cliente, monkeypatch):
    original = api.executar

    def com_proveniencia(img, etapas=None, params=None, dados_originais=None):
        saida = original(img, etapas, params)
        saida.relatorio["proveniencia_original"] = {"presente": False}
        return saida

    monkeypatch.setattr(api, "executar", com_proveniencia)
    rel = _enviar(cliente, _png()).json()["relatorio"]
    assert rel["proveniencia_original"] == {"presente": False}
    assert rel["c2pa_entrada"]["estado"] == "nao_detectado"


def test_jpeg_com_metadados(cliente):
    buf = BytesIO()
    exif = Image.Exif()
    exif[0x0131] = "Gerador de teste"
    Image.new("RGB", (48, 40), "green").save(buf, "JPEG", exif=exif)
    r = _enviar(cliente, buf.getvalue(), nome="foto.jpg", tipo="image/jpeg")
    assert r.status_code == 200
    rel = r.json()["relatorio"]
    assert rel["antes"]["exif"] is True
    assert rel["depois"]["tem_metadados"] is False
    assert rel["c2pa_entrada"]["estado"] == "nao_detectado"


def test_c2pa_da_entrada_nao_busca_manifesto_remoto(cliente):
    """Arquivo de terceiros não pode fazer o servidor buscar uma URL escolhida por quem envia."""
    import http.server
    import threading

    pytest.importorskip("c2pa")
    pedidos = []

    class Registro(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            pedidos.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    servidor = http.server.HTTPServer(("127.0.0.1", 0), Registro)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_port}/manifesto.c2pa"
        xmp = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
            'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dcterms="http://purl.org/dc/terms/" '
            f'dcterms:provenance="{url}"/></rdf:RDF></x:xmpmeta>'
        )
        buf = BytesIO()
        Image.new("RGB", (32, 32), "blue").save(buf, "JPEG", xmp=xmp.encode())
        r = _enviar(cliente, buf.getvalue(), nome="remoto.jpg", tipo="image/jpeg")
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert r.status_code == 200
    assert r.json()["relatorio"]["c2pa_entrada"] == {"c2pa": None, "estado": "remoto"}
    assert pedidos == []
