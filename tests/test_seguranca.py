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
