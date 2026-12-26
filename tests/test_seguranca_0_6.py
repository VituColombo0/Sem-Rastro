"""Controles de acesso da API que a suíte anterior não exercitava (auditoria 0.6).

Cada teste aqui falha se a proteção correspondente for removida ou afrouxada: token
Bearer comparado por inteiro, recusa de cliente remoto sem token, Host parecido com
localhost, fronteira da cota e limite do corpo lido em streaming (sem Content-Length).
"""

import asyncio
from io import BytesIO

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from PIL import Image

from semrastro import api

# Endereço da faixa reservada para documentação (RFC 5737): nunca é uma máquina real.
REMOTO = ("203.0.113.5", 50000)  # segredo-ok (IP fictício de documentação)
LIMITE = "limite-de-teste"


def _png():
    buf = BytesIO()
    Image.new("RGB", (40, 32), "red").save(buf, "PNG")
    return buf.getvalue()


def _multipart(png=None):
    png = _png() if png is None else png
    return (
        (
            f"--{LIMITE}\r\n"
            'Content-Disposition: form-data; name="arquivo"; filename="ok.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode()
        + png
        + (
            f"\r\n--{LIMITE}\r\n"
            'Content-Disposition: form-data; name="etapas"\r\n\r\n'
            f"metadados\r\n--{LIMITE}--\r\n"
        ).encode()
    )


@pytest.fixture
def sem_token(monkeypatch):
    for nome in ("SEMRASTRO_TOKEN", "SEMRASTRO_HOSTS", "COLAB_RELEASE_TAG"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(api, "_COTA", [])


@pytest.fixture
def local(sem_token):
    with TestClient(api.app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def remoto(sem_token):
    with TestClient(api.app, raise_server_exceptions=False, client=REMOTO) as c:
        yield c


def _limpar(cliente, **cabecalhos):
    return cliente.post(
        "/limpar",
        files={"arquivo": ("ok.png", _png(), "image/png")},
        data={"etapas": "metadados"},
        headers=cabecalhos,
    )


# --- Token Bearer -----------------------------------------------------------------


@pytest.mark.parametrize(
    "autorizacao",
    [
        "Bearer errado",
        "Bearer ",
        "Bearer",
        "Bearer tes",  # prefixo do token certo
        "Bearer teste-e-mais",  # token certo seguido de sobra
        "Bearer  teste",  # espaço a mais
        "teste",  # sem o esquema
        "Basic dGVzdGU6dGVzdGU=",
        "",
    ],
)
def test_token_errado_e_recusado(local, monkeypatch, autorizacao):
    monkeypatch.setenv("SEMRASTRO_TOKEN", "teste")  # segredo-ok
    r = _limpar(local, authorization=autorizacao)
    assert r.status_code == 401, autorizacao
    assert "imagem_png_base64" not in r.text


def test_token_certo_continua_aceito(local, monkeypatch):
    monkeypatch.setenv("SEMRASTRO_TOKEN", "teste")  # segredo-ok
    assert _limpar(local, authorization="Bearer teste").status_code == 200


def test_fronteira_exata_da_cota(local, monkeypatch):
    """A 30ª requisição do minuto passa; a 31ª é recusada."""
    monkeypatch.setenv("SEMRASTRO_TOKEN", "teste")  # segredo-ok
    cred = {"authorization": "Bearer teste"}
    api._COTA.extend([api.time.monotonic()] * 29)
    assert _limpar(local, **cred).status_code == 200
    assert len(api._COTA) == 30
    assert _limpar(local, **cred).status_code == 429
    # Requisição recusada pela cota não ocupa vaga na janela.
    assert len(api._COTA) == 30


def test_token_errado_nao_gasta_cota(local, monkeypatch):
    monkeypatch.setenv("SEMRASTRO_TOKEN", "teste")  # segredo-ok
    for _ in range(3):
        assert _limpar(local, authorization="Bearer errado").status_code == 401
    assert api._COTA == []


# --- Cliente remoto -----------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000"])
def test_cliente_remoto_sem_token_e_recusado_mesmo_com_host_local(remoto, host):
    """O cabeçalho Host é escolhido por quem envia; o endereço da conexão não é."""
    r = _limpar(remoto, Host=host)
    assert r.status_code == 403
    assert "SEMRASTRO_TOKEN" in r.json()["detail"]


def test_cliente_remoto_com_token(remoto, monkeypatch):
    monkeypatch.setenv("SEMRASTRO_TOKEN", "teste")  # segredo-ok
    assert _limpar(remoto, Host="127.0.0.1:8000").status_code == 401
    r = _limpar(remoto, Host="127.0.0.1:8000", authorization="Bearer teste")
    assert r.status_code == 200
    assert r.json()["imagem_png_base64"]


def test_cliente_local_sem_token_continua_aceito(sem_token):
    with TestClient(api.app, client=("127.0.0.1", 50000)) as c:
        assert _limpar(c, Host="127.0.0.1:8000").status_code == 200
    with TestClient(api.app, client=("::1", 50000)) as c:
        assert _limpar(c, Host="[::1]:8000").status_code == 200


# --- Host parecido com localhost (DNS rebinding) --------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "localhost.evil.com",
        "localhost.evil.com:8000",
        "127.0.0.1.evil.com",
        "127.0.0.1.nip.io",
        "evillocalhost.com",
        "evil-localhost",
        "localhost.",  # ponto final: outro nome no DNS, não o loopback garantido
        "xlocalhost",
        "::1.evil.com",
    ],
)
def test_host_parecido_com_localhost_e_recusado(local, host):
    assert local.get("/saude", headers={"Host": host}).status_code == 403
    assert _limpar(local, Host=host).status_code == 403


def test_hosts_extras_casam_pelo_nome_inteiro(local, monkeypatch):
    monkeypatch.setenv("SEMRASTRO_HOSTS", "semrastro.lan")
    assert local.get("/saude", headers={"Host": "semrastro.lan:8000"}).status_code == 200
    for host in ("semrastro.lan.evil.com", "x.semrastro.lan", "semrastro.lanx"):
        assert local.get("/saude", headers={"Host": host}).status_code == 403, host


# --- Limite do corpo lido em streaming --------------------------------------------------


def _asgi(cabecalhos, partes, cliente=("127.0.0.1", 50000)):
    """Chama a aplicação ASGI direto, com corpo em pedaços e cabeçalhos à escolha."""
    mensagens = [{"type": "http.request", "body": p, "more_body": True} for p in partes]
    mensagens.append({"type": "http.request", "body": b"", "more_body": False})
    enviadas = []

    async def receber():
        if mensagens:
            return mensagens.pop(0)
        return {"type": "http.disconnect"}

    async def enviar(msg):
        enviadas.append(msg)

    escopo = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/limpar",
        "raw_path": b"/limpar",
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in cabecalhos.items()],
        "client": cliente,
        "server": ("127.0.0.1", 8000),
    }
    asyncio.run(api.app(escopo, receber, enviar))
    return next(m["status"] for m in enviadas if m["type"] == "http.response.start")


def _pedacos(dados, n=256):
    return [dados[i : i + n] for i in range(0, len(dados), n)]


CABECALHOS = {"host": "127.0.0.1:8000", "content-type": f"multipart/form-data; boundary={LIMITE}"}


@pytest.fixture
def corpo(sem_token):
    dados = _multipart()
    # Controle: o mesmo corpo, dentro do limite, é processado. Assim o 413 abaixo só pode
    # vir da contagem durante a leitura, não de um corpo inválido.
    assert _asgi(CABECALHOS, _pedacos(dados)) == 200
    return dados


def test_corpo_sem_content_length_acima_do_limite(corpo, monkeypatch):
    monkeypatch.setattr(api, "MAX_CORPO", len(corpo) // 2)
    assert _asgi(CABECALHOS, _pedacos(corpo)) == 413


def test_content_length_mentiroso_nao_burla_o_limite(corpo, monkeypatch):
    monkeypatch.setattr(api, "MAX_CORPO", len(corpo) // 2)
    cab = {**CABECALHOS, "content-length": "100"}
    assert _asgi(cab, _pedacos(corpo)) == 413


def test_corpo_chunked_pelo_cliente_http(local, monkeypatch):
    """Envio real com Transfer-Encoding: chunked (gerador, sem Content-Length)."""
    dados = _multipart()

    def gerador():
        yield from _pedacos(dados)

    cab = {"content-type": CABECALHOS["content-type"]}
    assert local.post("/limpar", content=gerador(), headers=cab).status_code == 200
    monkeypatch.setattr(api, "MAX_CORPO", len(dados) // 2)
    r = local.post("/limpar", content=gerador(), headers=cab)
    assert r.status_code == 413
    assert "limite" in r.json()["detail"]
