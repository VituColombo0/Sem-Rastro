"""Abre o Sem-Rastro no navegador: sobe a API local e mostra a página de envio.

Uso: semrastro-app [--porta 8000] [--host 127.0.0.1] [--sem-navegador]
"""

import argparse
import ipaddress
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

PORTA_PADRAO = 8000
TENTATIVAS_PORTA = 20
TEMPO_PRONTO = 120.0
ROTAS_PRONTIDAO = ("/saude", "/plugins")


def eh_local(host):
    """Diz se o endereço só aceita conexões da própria máquina."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def reservar_porta(host, inicial=PORTA_PADRAO, tentativas=TENTATIVAS_PORTA):
    """Abre um socket em escuta na primeira porta livre a partir de ``inicial``.

    Devolver o socket já aberto evita que outro programa ocupe a porta entre a
    escolha e o início do servidor. Com ``inicial`` 0 o sistema escolhe a porta.
    """
    familia = socket.AF_INET6 if ":" in host else socket.AF_INET
    portas = [0] if inicial == 0 else range(inicial, min(inicial + tentativas, 65536))
    ultimo_erro = None
    for porta in portas:
        sock = socket.socket(familia, socket.SOCK_STREAM)
        if os.name != "nt":
            # No Windows, SO_REUSEADDR deixaria dois programas na mesma porta.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, porta))
            sock.listen(128)
        except OSError as erro:
            sock.close()
            ultimo_erro = erro
            continue
        sock.set_inheritable(True)
        return sock, sock.getsockname()[1]
    raise OSError(
        f"Nenhuma porta livre entre {inicial} e {inicial + tentativas - 1}: {ultimo_erro}"
    )


def endereco_navegador(host, porta):
    """Endereço que o navegador deve abrir (0.0.0.0 e :: viram o localhost)."""
    if host in ("0.0.0.0", ""):
        host = "127.0.0.1"
    elif host == "::":
        host = "::1"
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{porta}/"


def _responde(url, tempo):
    try:
        with urllib.request.urlopen(url, timeout=tempo) as resposta:
            return resposta.status
    except urllib.error.HTTPError as erro:
        return erro.code
    except (urllib.error.URLError, OSError, ValueError):
        return None


def esperar_pronto(base, limite=TEMPO_PRONTO, intervalo=0.25, abortar=None):
    """Espera a API responder 200 em /saude (ou em /plugins, se /saude não existir).

    Devolve a rota que respondeu ou ``None`` se o tempo acabar ou ``abortar`` for acionado.
    """
    base = base.rstrip("/")
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if abortar is not None and abortar.is_set():
            return None
        for rota in ROTAS_PRONTIDAO:
            codigo = _responde(base + rota, tempo=max(intervalo * 4, 1.0))
            if codigo == 200:
                return rota
            if codigo is None:
                break  # Ainda não escuta: não adianta tentar a outra rota agora.
        time.sleep(intervalo)
    return None


def hosts_nao_locais(hosts_extras):
    """Nomes de SEMRASTRO_HOSTS que não são do próprio computador (ex.: nome de túnel)."""
    nomes = [h.strip().lower() for h in (hosts_extras or "").split(",") if h.strip()]
    return [h for h in nomes if not (eh_local(h) or h.endswith(".localhost"))]


def avisos_host(host, token=None, hosts_extras=None):
    """Mensagens de segurança para quem expõe a API fora do localhost.

    Também avisa do caso do proxy reverso ou túnel local (nginx, cloudflared): eles
    falam com a API pelo 127.0.0.1, então sem SEMRASTRO_TOKEN todo pedido parece local,
    e pôr o nome público em SEMRASTRO_HOSTS abre POST /limpar para quem alcança o nome.
    """
    avisos = []
    externos = hosts_nao_locais(hosts_extras)
    if externos and not token:
        avisos.append(
            f"Atenção: SEMRASTRO_HOSTS aceita {', '.join(externos)} sem SEMRASTRO_TOKEN. "
            "Atrás de proxy reverso ou túnel local, todo pedido chega como 127.0.0.1 e a "
            "API fica aberta para quem alcança esse nome. Defina SEMRASTRO_TOKEN."
        )
    if eh_local(host):
        return avisos
    avisos += [
        f"Atenção: a API vai aceitar conexões de outras máquinas em {host}.",
        "Fora do localhost, toda requisição precisa do cabeçalho "
        "'Authorization: Bearer <SEMRASTRO_TOKEN>'.",
    ]
    if not token:
        avisos.append(
            "SEMRASTRO_TOKEN não está definido: acessos de outras máquinas serão recusados (403)."
        )
    return avisos


def criar_parser():
    ap = argparse.ArgumentParser(
        prog="semrastro-app",
        description="Sobe a API do Sem-Rastro e abre a página no navegador. Ctrl+C encerra.",
    )
    ap.add_argument(
        "--porta",
        type=int,
        default=PORTA_PADRAO,
        help=f"Porta inicial (padrão {PORTA_PADRAO}). Se estiver ocupada, tenta as seguintes. "
        "Use 0 para o sistema escolher.",
    )
    ap.add_argument(
        "--host",
        default="127.0.0.1",
        help="Endereço de escuta (padrão 127.0.0.1). Fora do localhost exige SEMRASTRO_TOKEN.",
    )
    ap.add_argument(
        "--sem-navegador", action="store_true", help="Não abre o navegador automaticamente"
    )
    ap.add_argument(
        "--tempo-limite",
        type=float,
        default=TEMPO_PRONTO,
        help=f"Segundos de espera pela API antes de desistir de abrir o navegador "
        f"(padrão {TEMPO_PRONTO:.0f})",
    )
    return ap


def ler_argumentos(argv=None):
    ap = criar_parser()
    args = ap.parse_args(argv)
    if not 0 <= args.porta <= 65535:
        ap.error("--porta deve estar entre 0 e 65535")
    if args.tempo_limite <= 0:
        ap.error("--tempo-limite deve ser positivo")
    return args


def _anunciar(base, abrir, limite, parar):
    rota = esperar_pronto(base, limite=limite, abortar=parar)
    if rota is None:
        if not parar.is_set():
            print(
                f"A API não respondeu em {limite:.0f} s. Veja as mensagens acima.",
                file=sys.stderr,
                flush=True,
            )
        return
    print(f"Sem-Rastro pronto em {base}", flush=True)
    print("Pressione Ctrl+C para encerrar.", flush=True)
    if abrir:
        try:
            webbrowser.open(base)
        except Exception as erro:  # Sem navegador gráfico não é erro fatal.
            print(f"Não consegui abrir o navegador ({erro}). Abra {base}", flush=True)


def main(argv=None):
    args = ler_argumentos(argv)
    for aviso in avisos_host(args.host, os.getenv("SEMRASTRO_TOKEN"), os.getenv("SEMRASTRO_HOSTS")):
        print(aviso, file=sys.stderr, flush=True)
    try:
        import uvicorn
    except ImportError:
        print(
            "Falta o extra 'api'. Instale com: pip install -e '.[api]' (ou uv sync --extra api)",
            file=sys.stderr,
        )
        return 2
    try:
        sock, porta = reservar_porta(args.host, args.porta)
    except OSError as erro:
        print(f"Falha: {erro}", file=sys.stderr)
        return 2
    if args.porta and porta != args.porta:
        print(f"Porta {args.porta} ocupada; usando {porta}.", flush=True)
    base = endereco_navegador(args.host, porta)
    print(f"Iniciando o Sem-Rastro em {base} ...", flush=True)

    parar = threading.Event()
    anunciador = threading.Thread(
        target=_anunciar,
        args=(base, not args.sem_navegador, args.tempo_limite, parar),
        name="anunciador",
        daemon=True,
    )
    config = uvicorn.Config("semrastro.api:app", log_level="warning", access_log=False)
    servidor = uvicorn.Server(config)
    anunciador.start()
    try:
        # O servidor roda na thread principal para o uvicorn tratar o Ctrl+C sozinho.
        servidor.run(sockets=[sock])
    except KeyboardInterrupt:
        pass
    finally:
        parar.set()
        sock.close()
    print("Sem-Rastro encerrado.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
