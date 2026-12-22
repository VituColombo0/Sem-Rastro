"""Lançador semrastro-app: porta livre, argumentos e espera pela prontidão, sem navegador."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from semrastro import app


class _Falso(BaseHTTPRequestHandler):
    def do_GET(self):
        codigo = self.server.rotas.get(self.path, 404)
        self.send_response(codigo)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


@pytest.fixture
def servidor_falso():
    servidores = []

    def criar(rotas):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Falso)
        srv.rotas = rotas
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servidores.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}/"

    yield criar
    for srv in servidores:
        srv.shutdown()
        srv.server_close()


def test_reserva_primeira_porta_livre():
    sock, porta = app.reservar_porta("127.0.0.1", 0)
    try:
        assert porta > 0
        assert sock.getsockname()[1] == porta
    finally:
        sock.close()


def test_pula_porta_ocupada():
    ocupado = socket.socket()
    ocupado.bind(("127.0.0.1", 0))
    ocupado.listen()
    inicial = ocupado.getsockname()[1]
    try:
        sock, porta = app.reservar_porta("127.0.0.1", inicial, tentativas=50)
        sock.close()
    finally:
        ocupado.close()
    assert porta != inicial
    assert inicial < porta < inicial + 50


def test_sem_porta_livre_explica(monkeypatch):
    class Recusa:
        def __init__(self, *a):
            pass

        def setsockopt(self, *a):
            pass

        def bind(self, endereco):
            raise OSError("ocupada")

        def close(self):
            pass

    monkeypatch.setattr(app.socket, "socket", Recusa)
    with pytest.raises(OSError, match="Nenhuma porta livre entre 9000 e 9002"):
        app.reservar_porta("127.0.0.1", 9000, tentativas=3)


def test_argumentos_padrao():
    args = app.ler_argumentos([])
    assert args.porta == 8000
    assert args.host == "127.0.0.1"
    assert args.sem_navegador is False


def test_argumentos_personalizados():
    args = app.ler_argumentos(["--porta", "8123", "--host", "0.0.0.0", "--sem-navegador"])
    assert (args.porta, args.host, args.sem_navegador) == (8123, "0.0.0.0", True)


@pytest.mark.parametrize(
    "extra", [["--porta", "70000"], ["--porta", "-1"], ["--tempo-limite", "0"]]
)
def test_argumentos_invalidos(extra, capsys):
    with pytest.raises(SystemExit) as saida:
        app.ler_argumentos(extra)
    assert saida.value.code == 2
    assert "--" in capsys.readouterr().err


def test_endereco_navegador():
    assert app.endereco_navegador("127.0.0.1", 8000) == "http://127.0.0.1:8000/"
    assert app.endereco_navegador("0.0.0.0", 8001) == "http://127.0.0.1:8001/"
    assert app.endereco_navegador("::", 8002) == "http://[::1]:8002/"


def test_avisos_fora_do_localhost():
    assert app.avisos_host("127.0.0.1") == []
    assert app.avisos_host("localhost") == []
    assert app.avisos_host("::1") == []
    sem_token = " ".join(app.avisos_host("0.0.0.0"))
    assert "SEMRASTRO_TOKEN" in sem_token and "403" in sem_token
    com_token = " ".join(app.avisos_host("0.0.0.0", token="x"))
    assert "Authorization" in com_token and "403" not in com_token


def test_espera_usa_saude_quando_existe(servidor_falso):
    base = servidor_falso({"/saude": 200, "/plugins": 200})
    assert app.esperar_pronto(base, limite=5, intervalo=0.05) == "/saude"


def test_espera_cai_para_plugins(servidor_falso):
    base = servidor_falso({"/plugins": 200})
    assert app.esperar_pronto(base, limite=5, intervalo=0.05) == "/plugins"


def test_espera_desiste_no_tempo(servidor_falso):
    base = servidor_falso({"/plugins": 500})
    assert app.esperar_pronto(base, limite=0.3, intervalo=0.05) is None


def test_espera_servidor_que_demora_a_subir():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    porta = sock.getsockname()[1]
    sock.close()  # Ninguém escuta ainda: as primeiras tentativas falham.
    resultado = {}

    def subir():
        servidor = ThreadingHTTPServer(("127.0.0.1", porta), _Falso)
        servidor.rotas = {"/plugins": 200}
        resultado["srv"] = servidor
        servidor.serve_forever()

    temporizador = threading.Timer(0.4, subir)
    temporizador.start()
    try:
        rota = app.esperar_pronto(f"http://127.0.0.1:{porta}", limite=10, intervalo=0.05)
    finally:
        temporizador.join(0.1)
        if "srv" in resultado:
            resultado["srv"].shutdown()
            resultado["srv"].server_close()
    assert rota == "/plugins"


def test_espera_abortada():
    parar = threading.Event()
    parar.set()
    assert app.esperar_pronto("http://127.0.0.1:9", limite=5, abortar=parar) is None


def test_anuncio_abre_navegador_so_quando_pedido(servidor_falso, monkeypatch, capsys):
    abertos = []
    monkeypatch.setattr(app.webbrowser, "open", abertos.append)
    base = servidor_falso({"/plugins": 200})
    app._anunciar(base, False, 5, threading.Event())
    assert abertos == []
    app._anunciar(base, True, 5, threading.Event())
    assert abertos == [base]
    assert "pronto em" in capsys.readouterr().out


def test_main_sobe_e_encerra_sem_navegador(monkeypatch, capsys):
    """Fluxo completo com um uvicorn falso: reserva a porta, anuncia e fecha o socket."""
    abertos = []
    monkeypatch.setattr(app.webbrowser, "open", abertos.append)
    vistos = {}

    class ServidorFalso:
        def __init__(self, config):
            vistos["app"] = config.app

        def run(self, sockets):
            vistos["porta"] = sockets[0].getsockname()[1]
            raise KeyboardInterrupt  # Simula o Ctrl+C.

    import uvicorn

    monkeypatch.setattr(uvicorn, "Server", ServidorFalso)
    assert app.main(["--porta", "0", "--sem-navegador"]) == 0
    assert vistos["app"] == "semrastro.api:app"
    assert vistos["porta"] > 0
    assert abertos == []
    assert "encerrado" in capsys.readouterr().out
