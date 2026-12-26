"""API local com validação antes da decodificação e fila limitada por processo."""

import asyncio
import base64
import hashlib
import inspect
import io
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from hmac import compare_digest
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, UnidentifiedImageError
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile

from .imagens import FORMATOS, LimiteImagem, validar
from .pagina import HTML
from .pipeline import ALIAS, COMPLETO, PADRAO, executar, parametros_modelo, planejar
from .plugins import carregar_todos
from .plugins.regeneracao import modelos

try:
    from . import __version__ as VERSAO
except ImportError:
    VERSAO = "0.4.0"

app = FastAPI(title="Sem-Rastro", version=VERSAO)
MAX_ARQUIVO = 12 * 1024**2
MAX_CORPO = MAX_ARQUIVO + 64 * 1024
MAX_PIXELS = 8_000_000
TEMPO_UPLOAD = 15
TEMPO_TAREFA = 90
_VAGAS = threading.BoundedSemaphore(3)
_TRABALHADOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="imagem")
_COTA_LOCK = threading.Lock()
_COTA = []
_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
# O arquivo enviado é de terceiros: nunca seguir a URL de manifesto remoto que ele aponte
# (evita o servidor fazer requisições para endereços escolhidos por quem envia).
_C2PA_LOCAL = {"verify": {"remote_manifest_fetch": False, "ocsp_fetch": False}}


# Hosts aceitos sem SEMRASTRO_TOKEN. Sem esta lista, um site qualquer pode apontar o
# próprio domínio para 127.0.0.1 (DNS rebinding) e ler as respostas da API local.
_HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1", "::1"})
_SITES_PERMITIDOS = frozenset({"same-origin", "none"})


def _nome_host(valor):
    """Nome do cabeçalho Host sem a porta (IPv6 vem entre colchetes)."""
    valor = valor.strip().lower()
    if valor.startswith("["):
        return valor[1:].partition("]")[0]
    return valor.rpartition(":")[0] if valor.count(":") == 1 else valor


def _host_permitido(request):
    if os.getenv("SEMRASTRO_TOKEN"):
        return True  # com token, ele é a proteção (o navegador de outro site não o tem)
    if os.getenv("COLAB_RELEASE_TAG"):
        # No Colab o servidor roda numa máquina do Google atrás do proxy do Colab, não no
        # loopback de quem navega; o Host que chega é o do proxy.
        return True
    extras = {h.strip().lower() for h in os.getenv("SEMRASTRO_HOSTS", "").split(",") if h.strip()}
    host = _nome_host(request.headers.get("host", ""))
    if "*" in extras or host in extras or host in _HOSTS_LOCAIS or host.endswith(".localhost"):
        return True
    # Cliente de testes do Starlette (endereço que nenhuma conexão real tem).
    return host == "testserver" and bool(request.client) and request.client.host == "testclient"


def _origem_cruzada(request):
    """POST vindo de outro site (CSRF): o navegador manda Sec-Fetch-Site ou Origin."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site.strip().lower() not in _SITES_PERMITIDOS
    origem = request.headers.get("origin")
    if origem is None:
        return False  # curl, scripts: não é navegador
    return urlsplit(origem.strip()).netloc.lower() != request.headers.get("host", "").lower()


def _csp(html):
    """Política da página: só os scripts embutidos (por hash), sem nenhum recurso externo."""
    blocos = re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.S)
    hashes = " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(b.encode()).digest()).decode() + "'"
        for b in blocos
    )
    origem_scripts = hashes or "'none'"
    return (
        f"default-src 'none'; script-src {origem_scripts}; "
        "style-src 'unsafe-inline'; img-src blob: data:; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'"
    )


_CSP = _csp(HTML)


@app.middleware("http")
async def _protecoes(request: Request, chamar_proximo):
    if not _host_permitido(request):
        return JSONResponse(
            status_code=403,
            content={"detail": "Host não permitido. Use 127.0.0.1 ou defina SEMRASTRO_TOKEN."},
        )
    if _origem_cruzada(request):
        return JSONResponse(
            status_code=403, content={"detail": "Requisição de outro site recusada"}
        )
    resposta = await chamar_proximo(request)
    resposta.headers.setdefault("X-Content-Type-Options", "nosniff")
    resposta.headers.setdefault("Referrer-Policy", "no-referrer")
    resposta.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    return resposta


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def pagina():
    return HTMLResponse(HTML, headers={"Content-Security-Policy": _CSP})


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    # O ícone já vem embutido na página; responde vazio para o navegador não registrar 404.
    return Response(status_code=204)


@app.get("/plugins")
def plugins():
    return {
        "padrao": PADRAO,
        "completo": COMPLETO,
        "aliases": ALIAS,
        "modelos": modelos(),
        "ordem": "metadados sempre por último",
        "plugins": {
            nome: {
                "versao": cls.versao,
                "parametros": cls.parametros,
                "limites": cls.limites,
                "disponivel": not cls.faltantes(),
                "dependencias_ausentes": cls.faltantes(),
            }
            for nome, cls in carregar_todos().items()
        },
    }


@lru_cache(maxsize=1)
def _gpu():
    """Diz se há GPU CUDA para a regeneração (consulta feita uma vez por processo)."""
    try:
        import torch
    except ImportError:
        return False
    try:
        return bool(torch.cuda.is_available())
    except RuntimeError:
        return False


@app.get("/saude")
def saude():
    """Estado do servidor para o app web: versão, GPU, etapas, modos e limites."""
    disponiveis = [nome for nome, cls in carregar_todos().items() if not cls.faltantes()]
    return {
        "ok": True,
        "versao": VERSAO,
        "gpu": _gpu(),
        "etapas_disponiveis": disponiveis,
        "modos": {"completo": list(COMPLETO), "rapido": ["metadados"]},
        "limites": {
            "arquivo_bytes": MAX_ARQUIVO,
            "pixels": MAX_PIXELS,
            "formatos": list(FORMATOS),
        },
    }


def _aceita_originais(funcao):
    """Compatibilidade: só passa os bytes originais se executar() tiver esse parâmetro."""
    try:
        return "dados_originais" in inspect.signature(funcao).parameters
    except (TypeError, ValueError):
        return False


def _c2pa_entrada(dados, mime):
    """Diz se a entrada traz manifesto C2PA, lendo só o que está no arquivo.

    Presença de manifesto não equivale a autenticação da assinatura. Um manifesto
    apenas referenciado por URL vira estado "remoto" e não é buscado.
    """
    try:
        import c2pa
    except ImportError:
        return {"c2pa": None, "estado": "indisponivel"}
    erro = c2pa.C2paError
    invalidos = tuple(
        getattr(erro, n) for n in ("Manifest", "Decoding", "Verify") if hasattr(erro, n)
    )
    try:
        with c2pa.Context(c2pa.Settings.from_dict(_C2PA_LOCAL)) as contexto:
            with c2pa.Reader(mime, io.BytesIO(dados), context=contexto):
                return {"c2pa": True, "estado": "detectado"}
    except erro as exc:
        if isinstance(exc, erro.ManifestNotFound):
            return {"c2pa": False, "estado": "nao_detectado"}
        if isinstance(exc, getattr(erro, "RemoteManifest", ())) or str(exc).startswith("Remote"):
            return {"c2pa": None, "estado": "remoto"}
        if invalidos and isinstance(exc, invalidos):
            return {"c2pa": None, "estado": "invalido", "motivo": type(exc).__name__}
        return {"c2pa": None, "estado": "erro", "motivo": type(exc).__name__}
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        return {"c2pa": None, "estado": "erro", "motivo": type(exc).__name__}


def _autorizar(request):
    token = os.getenv("SEMRASTRO_TOKEN")
    if not token:
        if not request.client or request.client.host not in ("127.0.0.1", "::1", "testclient"):
            raise HTTPException(403, "Configure SEMRASTRO_TOKEN para acesso remoto")
        return
    if not compare_digest(
        request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()
    ):
        raise HTTPException(401, "Credencial inválida")
    with _COTA_LOCK:
        agora = time.monotonic()
        _COTA[:] = [t for t in _COTA if agora - t < 60]
        if len(_COTA) >= 30:
            raise HTTPException(429, "Cota de 30 requisições por minuto atingida")
        _COTA.append(agora)


async def _entrada(request):
    try:
        tamanho = int(request.headers.get("content-length", "0"))
    except ValueError as exc:
        raise HTTPException(400, "Tamanho inválido") from exc
    if tamanho < 0 or tamanho > MAX_CORPO:
        raise HTTPException(413, "Corpo acima do limite")
    tipo = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if tipo != "multipart/form-data":
        raise HTTPException(415, "Use multipart/form-data")
    # A contagem inclui corpos sem Content-Length. Nenhum multipart é analisado antes do limite.
    corpo = bytearray()
    async for parte in request.stream():
        if len(corpo) + len(parte) > MAX_CORPO:
            raise HTTPException(413, "Corpo acima do limite")
        corpo.extend(parte)

    async def receber():
        return {"type": "http.request", "body": bytes(corpo), "more_body": False}

    limitado = Request(request.scope, receive=receber)
    async with limitado.form(max_files=1, max_fields=2, max_part_size=512) as form:
        arquivo = form.get("arquivo")
        etapas = form.get("etapas")
        modelo = form.get("modelo")
        if (modelo is not None and not isinstance(modelo, str)) or len(form.multi_items()) != len(
            form
        ):
            raise HTTPException(422, "Modelo inválido ou campo repetido")
        if not isinstance(arquivo, UploadFile) or (
            etapas is not None and not isinstance(etapas, str)
        ):
            raise HTTPException(422, "Informe arquivo e, opcionalmente, etapas")
        if set(form) - {"arquivo", "etapas", "modelo"}:
            raise HTTPException(422, "Campo inesperado")
        try:
            params = parametros_modelo(etapas, modelo)
            plano = planejar(etapas, params)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if any(p.faltantes() for p in plano):
            raise HTTPException(503, "Etapa indisponível. Consulte /plugins.")
        dados = await arquivo.read(MAX_ARQUIVO + 1)
        if len(dados) > MAX_ARQUIVO:
            raise HTTPException(413, "Arquivo acima de 12 MiB")
        return dados, etapas, params


def _processar(dados, etapas, params):
    try:
        with Image.open(io.BytesIO(dados), formats=FORMATOS) as img:
            validar(img, MAX_PIXELS)
            try:
                img.load()
            except RuntimeError as exc:
                # O pillow_heif recusa assim um HEIC cujo fluxo contradiz o cabeçalho.
                raise ValueError("Imagem malformada") from exc
            formato = img.format
            try:
                if _aceita_originais(executar):
                    resultado = executar(img, etapas, params, dados_originais=dados)
                else:
                    resultado = executar(img, etapas, params)
            except (ImportError, RuntimeError, OSError) as exc:
                raise HTTPException(503, "Falha no processamento ou na verificação") from exc
    except (LimiteImagem, Image.DecompressionBombError) as exc:
        raise HTTPException(413, "Resolução acima do limite") from exc
    except UnidentifiedImageError as exc:
        raise HTTPException(415, "Formato inválido ou não suportado") from exc
    except (ValueError, SyntaxError, OSError, EOFError) as exc:
        raise HTTPException(422, "Imagem inválida ou incompatível com as etapas") from exc
    rel = resultado.relatorio
    if formato in _MIME:
        # Leitura local (sem buscar manifesto remoto) do C2PA da entrada; complementa
        # proveniencia_original, que traz assinante, gerador e tipo de fonte.
        rel["c2pa_entrada"] = _c2pa_entrada(dados, _MIME[formato])
    if rel["estado"] == "inconclusivo":
        return JSONResponse(status_code=503, content={"relatorio": rel})
    return JSONResponse(
        {"relatorio": rel, "imagem_png_base64": base64.b64encode(resultado.png).decode("ascii")}
    )


_FORM = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["arquivo"],
                    "properties": {
                        "arquivo": {"type": "string", "format": "binary"},
                        "etapas": {"type": "string"},
                        "modelo": {"type": "string"},
                    },
                }
            }
        },
    }
}


@app.post("/limpar", openapi_extra=_FORM)
async def limpar(request: Request):
    _autorizar(request)
    if not _VAGAS.acquire(blocking=False):
        raise HTTPException(429, "Fila cheia. Tente novamente mais tarde.")
    tarefa = None
    try:
        dados, etapas, params = await asyncio.wait_for(_entrada(request), TEMPO_UPLOAD)
        tarefa = _TRABALHADOR.submit(_processar, dados, etapas, params)
        # Mesmo se o cliente desistir, a vaga continua ocupada até o trabalho terminar.
        tarefa.add_done_callback(lambda _: _VAGAS.release())
        return await asyncio.wait_for(asyncio.wrap_future(tarefa), TEMPO_TAREFA)
    except MultipartParseError as exc:
        raise HTTPException(400, "Multipart inválido") from exc
    except asyncio.TimeoutError as exc:
        raise HTTPException(408 if tarefa is None else 504, "Tempo limite excedido") from exc
    finally:
        if tarefa is None:
            _VAGAS.release()
