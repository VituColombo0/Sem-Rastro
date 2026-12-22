"""Revisão de segurança da 0.5.0: cada teste reproduz um problema encontrado."""

import http.server
import re
import threading
from io import BytesIO
from pathlib import Path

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


@pytest.mark.parametrize(
    "host",
    ["site-do-atacante.example", "site.example:8000", "10.0.0.5"],  # segredo-ok (IP fictício)
)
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


# --- semrastro-meta: zip bomba em DOCX e terminal ---------------------------------


def _docx(caminho, core=b"<cp:coreProperties xmlns:cp='x'/>"):
    import zipfile

    ct = (
        '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types"><Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("word/document.xml", "<w:document xmlns:w='x'/>")
        z.writestr("docProps/core.xml", core)
    return caminho


def test_docx_com_parte_xml_enorme_e_recusado(tmp_path, monkeypatch):
    """core.xml de 1,5 GiB (DOCX de 1,5 MB) era lido inteiro: 3 GB de RAM medidos."""
    monkeypatch.setattr(OF, "MAX_PARTE_XML", 4096)
    grande = (
        b"<cp:coreProperties xmlns:cp='x'><cp:title>"
        + b" " * 8192
        + b"t</cp:title></cp:coreProperties>"
    )
    entrada = _docx(tmp_path / "bomba.docx", grande)
    with pytest.raises(ValueError, match="grande demais"):
        OF.limpar_arquivo(entrada, tmp_path / "saida.docx")
    with pytest.raises(ValueError, match="grande demais"):
        OF.inspecionar(entrada)
    assert not (tmp_path / "saida.docx").exists()
    # Documento normal continua sendo limpo.
    r = OF.limpar_arquivo(_docx(tmp_path / "ok.docx"), tmp_path / "ok-limpo.docx")
    assert r["tipo"] == "docx"


def test_semrastro_meta_nao_imprime_controle_cru(tmp_path, capsys):
    """Nome de arquivo com ESC ia cru para o terminal (sequências de controle)."""
    from semrastro import cli_meta

    pasta = tmp_path / "entrada"
    pasta.mkdir()
    _docx(pasta / "doc\x1b]0;titulo\x07.docx")
    (pasta / "nota\x1b[2J.txt").write_text("texto")
    assert cli_meta.main([str(pasta), str(tmp_path / "saida")]) in (0, 1)
    saida = capsys.readouterr().out
    assert "\x1b" not in saida and "\x07" not in saida
    assert "\\x1b]0;titulo\\x07" in saida and "\\x1b[2J" in saida


def test_nomes_no_zip_da_pagina_nao_saem_da_pasta():
    """Nome como ..\\..\\x.png (válido no Linux) virava entrada de ZIP que escapa ao extrair."""
    import json
    import shutil
    import subprocess

    from semrastro.pagina import HTML

    node = shutil.which("node")
    if not node:
        pytest.skip("node ausente")
    linha = re.search(r"^const base=.*$", HTML, re.M).group(0)
    nomes = ["..\\..\\evil.png", "a/b.png", ".bashrc.png", "x\x1b:y?.jpg", "foto.final.png", ".png"]
    js = f"{linha}\nconsole.log(JSON.stringify({json.dumps(nomes)}.map(base)));"
    saida = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True).stdout)
    for nome in saida:
        assert nome and not re.search(r'[\\/:*?"<>|\x00-\x1f]', nome) and not nome.startswith(".")
    assert saida[4] == "foto.final"


def test_scripts_baixam_uv_fixo_e_so_por_https():
    """O instalador do uv vinha sem versão e sem travar o protocolo (curl | sh)."""
    raiz = Path(__file__).resolve().parent.parent / "scripts"
    sh = (raiz / "iniciar.sh").read_text()
    ps = (raiz / "iniciar.ps1").read_text()
    assert "--proto '=https'" in sh and "--https-only" in sh
    assert "| sh" not in sh, "baixar inteiro antes de executar"
    assert re.search(r"astral\.sh/uv/\$\{UV_VERSAO:-\d+\.\d+\.\d+\}/install\.sh", sh)
    assert "Tls12" in ps and re.search(r"astral\.sh/uv/\$uvVersao/install\.ps1", ps)
    assert "http://" not in sh + ps
