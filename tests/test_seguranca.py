"""Revisão de segurança da 0.5.0: cada teste reproduz um problema encontrado."""

import http.server
import threading
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from semrastro import detectores as D
from semrastro import outros_formatos as OF

c2pa = pytest.importorskip("c2pa")


@pytest.fixture
def servidor_espiao():
    """Servidor HTTP local que só registra os pedidos recebidos."""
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
        yield f"http://127.0.0.1:{servidor.server_port}/manifesto.c2pa", pedidos
    finally:
        servidor.shutdown()
        servidor.server_close()


def _xmp_remoto(url):
    return (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dcterms="http://purl.org/dc/terms/" '
        f'dcterms:provenance="{url}"/></rdf:RDF></x:xmpmeta>'
    )


def _jpeg_remoto(url):
    b = BytesIO()
    Image.new("RGB", (16, 16), "blue").save(b, "JPEG", xmp=_xmp_remoto(url).encode())
    return b.getvalue()


def _png_remoto(url):
    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp", _xmp_remoto(url))
    b = BytesIO()
    Image.new("RGB", (16, 16), "blue").save(b, "PNG", pnginfo=info)
    return b.getvalue()


# --- C2PA sem rede em todos os caminhos -------------------------------------------


def test_leitor_padrao_do_c2pa_busca_a_url(servidor_espiao):
    """Controle: sem o contexto local, o c2pa faz a requisição (o risco é real)."""
    url, pedidos = servidor_espiao
    with pytest.raises(c2pa.C2paError):
        c2pa.Reader("image/jpeg", BytesIO(_jpeg_remoto(url))).close()
    assert pedidos, "o c2pa instalado não busca manifesto remoto; teste de controle inválido"


def test_semrastro_meta_nao_busca_manifesto_remoto(servidor_espiao, tmp_path):
    """outros_formatos usava c2pa.Reader sem contexto: buscava a URL do arquivo."""
    url, pedidos = servidor_espiao
    arquivo = tmp_path / "remoto.jpg"
    arquivo.write_bytes(_jpeg_remoto(url))
    assert OF._leitor_c2pa(arquivo, "image/jpeg") is False
    assert pedidos == []


@pytest.mark.parametrize("fabrica,mime", [(_jpeg_remoto, "image/jpeg"), (_png_remoto, None)])
def test_detectores_nao_buscam_manifesto_remoto(servidor_espiao, fabrica, mime):
    url, pedidos = servidor_espiao
    dados = fabrica(url)
    assert D.c2pa_bytes(dados, mime or "image/png")["c2pa"] is None
    assert D.proveniencia(dados, mime)["c2pa"] is None
    assert pedidos == []


def test_sem_volta_para_leitura_padrao(monkeypatch):
    """Se o contexto não puder ser criado, não há leitura com as opções padrão (que buscam)."""
    chamadas = []

    def leitor(*args, **kwargs):
        chamadas.append(kwargs)
        raise AssertionError("não deveria abrir o leitor")

    def contexto_quebrado(*args, **kwargs):
        raise TypeError("sem suporte a contexto")

    monkeypatch.setattr(c2pa, "Reader", leitor)
    monkeypatch.setattr(c2pa, "Context", contexto_quebrado)
    assert D.proveniencia(_png_remoto("http://127.0.0.1:9/x"))["c2pa"] is None
    assert chamadas == []


# --- API local: CSRF, DNS rebinding e cabeçalhos --------------------------------


def _png():
    b = BytesIO()
    Image.new("RGB", (24, 16), "red").save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def api_local(monkeypatch):
    from fastapi.testclient import TestClient

    from semrastro import api

    for nome in ("SEMRASTRO_TOKEN", "SEMRASTRO_HOSTS", "COLAB_RELEASE_TAG"):
        monkeypatch.delenv(nome, raising=False)
    with TestClient(api.app, raise_server_exceptions=False) as c:
        yield c


def _limpar(cliente, **cabecalhos):
    return cliente.post(
        "/limpar",
        files={"arquivo": ("a.png", _png(), "image/png")},
        data={"etapas": "metadados"},
        headers=cabecalhos,
    )


@pytest.mark.parametrize(
    "cabecalhos",
    [
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://site-qualquer.example"},
        {"Sec-Fetch-Site": "same-site", "Origin": "http://localhost:3000"},
        {"Origin": "https://site-qualquer.example"},  # navegador sem Sec-Fetch-Site
        {"Origin": "null"},  # iframe isolado / arquivo local
    ],
)
def test_post_de_outro_site_e_recusado(api_local, cabecalhos):
    """Um site aberto no navegador conseguia mandar POST /limpar para a API local."""
    r = _limpar(api_local, **cabecalhos)
    assert r.status_code == 403
    assert "outro site" in r.json()["detail"]


@pytest.mark.parametrize(
    "cabecalhos",
    [
        {},  # curl / scripts
        {"Sec-Fetch-Site": "same-origin", "Origin": "http://testserver"},
        {"Origin": "http://testserver"},
    ],
)
def test_post_da_propria_pagina_continua(api_local, cabecalhos):
    assert _limpar(api_local, **cabecalhos).status_code == 200


@pytest.mark.parametrize("host", ["site-do-atacante.example", "site.example:8000", "10.0.0.5"])
def test_host_estranho_sem_token_e_recusado(api_local, host):
    """DNS rebinding: domínio do atacante apontado para 127.0.0.1 lia a API local."""
    assert api_local.get("/saude", headers={"Host": host}).status_code == 403
    assert _limpar(api_local, Host=host).status_code == 403


@pytest.mark.parametrize(
    "host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "app.localhost"]
)
def test_hosts_locais_aceitos(api_local, host):
    assert api_local.get("/saude", headers={"Host": host}).status_code == 200


def test_hosts_extras_token_e_colab(api_local, monkeypatch):
    estranho = {"Host": "semrastro.lan:8000"}
    assert api_local.get("/saude", headers=estranho).status_code == 403
    monkeypatch.setenv("SEMRASTRO_HOSTS", "outro.lan, semrastro.lan")
    assert api_local.get("/saude", headers=estranho).status_code == 200
    monkeypatch.delenv("SEMRASTRO_HOSTS")
    monkeypatch.setenv("COLAB_RELEASE_TAG", "release-colab")
    assert api_local.get("/saude", headers=estranho).status_code == 200
    monkeypatch.delenv("COLAB_RELEASE_TAG")
    # Com token, o Host não importa: o token é a proteção (e continua exigido).
    monkeypatch.setenv("SEMRASTRO_TOKEN", "segredo-de-teste")  # segredo-ok
    assert api_local.get("/saude", headers=estranho).status_code == 200
    assert _limpar(api_local, Host="semrastro.lan").status_code == 401


def test_pagina_tem_csp_que_cobre_o_script(api_local):
    import base64
    import hashlib
    import re

    r = api_local.get("/")
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "connect-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("script-src", 1)[1].split(";", 1)[0]
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", r.text, re.S)
    assert scripts
    for s in scripts:
        h = base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()
        assert f"'sha256-{h}'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"


def test_pagina_nao_usa_html_com_dados():
    """Nomes de arquivo e relatório só entram na página como texto."""
    from semrastro.pagina import HTML

    script = HTML.split("<script>", 1)[1]
    for sumidouro in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sumidouro not in script
