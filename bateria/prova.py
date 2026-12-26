"""Prova com marcas inseridas e leitores independentes. Execute com python -m bateria.prova.

Para uma checagem rápida em CPU, use --limite 2 --modo sem_difusao.
"""

import argparse
import io
import json
import os
import re
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from statistics import mean
from time import perf_counter

import numpy as np
from PIL import Image, ImageOps

from semrastro import detectores
from semrastro.arquivos import publicar, publicar_json
from semrastro.experimentos import amostras, nova_execucao, referencia
from semrastro.imagens import normalizar, validar
from semrastro.percepcao import META_LPIPS, META_SSIM, atende_metas, lpips
from semrastro.pipeline import CEGO, COMPLETO, executar, planejar

from . import espectro
from . import ressincronizar as rs
from .assinatura import ARQUIVOS, CHAVE, Assinatura
from .estatistica import (
    TAXAS_FALSO_POSITIVO,
    cauda_inferior,
    cauda_superior,
    minimo_para_taxa,
    p_bicaudal,
)

# dwt_dct e espectro não entraram na calibração do modo cego (0.3.12). A espectral,
# porém, orientou a escolha da dessincronização na 0.4.0, nas mesmas fontes da prova:
# desde então ela não mede marca desconhecida. Só dwt_dct segue fora das decisões.
FAMILIAS = ("dwt_novo", "rivagan", "stable_signature", "trustmark", "dwt_dct", "espectro")
DESCONHECIDAS = ("dwt_dct",)
LIMIAR = 0.85
SEM_DIFUSAO = ("dessincronizar", "metadados")
MODOS = {"completo": COMPLETO, "cego": CEGO, "sem_difusao": SEM_DIFUSAO}
# Versão 1: DWT com 12 caracteres hexadecimais em ASCII (24 dos 96 bits fixos).
# Versão 2: DWT com 12 bytes do resumo, bits uniformes. Provas antigas seguem legíveis.
VERSAO_CARGA = 2
HEX64 = re.compile(rb"[0-9a-f]{64}")


def carga(semente, familia, identificador, versao=VERSAO_CARGA):
    """Varia as mensagens de DWT, RivaGAN e TrustMark por arquivo. A assinatura SD2 tem chave pública fixa."""
    if versao not in (1, 2):
        raise ValueError("Versão de carga desconhecida")
    digest = sha256(f"{semente}/{familia}/{identificador}".encode()).digest()
    if familia == "stable_signature":
        return np.array([int(i) for i in CHAVE], dtype=np.uint8)
    if familia == "trustmark":
        return digest.hex()[:8]
    if familia == "rivagan":
        return np.unpackbits(np.frombuffer(digest[:4], np.uint8))
    if familia == "espectro":
        return np.unpackbits(np.frombuffer(digest[:4], np.uint8))
    if familia in ("dwt_novo", "dwt_dct"):
        if versao == 1:
            return np.unpackbits(np.frombuffer(digest.hex()[:12].encode("ascii"), np.uint8))
        return np.unpackbits(np.frombuffer(digest[:12], np.uint8))
    raise ValueError(familia)


def correspondencia(esperado, lido):
    esperado = np.asarray(esperado)
    bits = np.asarray(lido).flatten()
    if (
        not bits.size
        or esperado.shape != bits.shape
        or not np.isin(esperado, [0, 1]).all()
        or not np.isin(bits, [0, 1]).all()
    ):
        raise ValueError("Bits ausentes ou inválidos")
    acertos = int(np.count_nonzero(esperado == bits))
    n = len(bits)
    return {
        "bits": n,
        "acertos": acertos,
        "fracao": acertos / n,
        "positivo": acertos / n >= LIMIAR,
        "invertida": (n - acertos) / n >= LIMIAR,
        # O limiar de 85% serve para afirmar presença. Para afirmar remoção,
        # o valor-p mostra o sinal residual abaixo do limiar.
        "p_valor": cauda_superior(n, acertos),
        "p_valor_inversao": cauda_inferior(n, acertos),
        "p_bicaudal": p_bicaudal(n, acertos),
    }


class Ensaio:
    def __init__(self, familia, modelos):
        if familia not in FAMILIAS:
            raise ValueError(familia)
        self.familia = familia
        self.assinatura = Assinatura(modelos) if familia == "stable_signature" else None
        self.metodo = {"rivagan": "rivaGan", "dwt_dct": "dwtDct"}.get(familia, "dwtDctSvd")
        if familia == "rivagan":
            from imwatermark import WatermarkEncoder

            WatermarkEncoder.loadModel()

    def aplicar(self, img, bits):
        if self.familia == "trustmark":
            return detectores.inserir_trustmark(img, bits)
        if self.assinatura:
            return self.assinatura.marcar(img)
        if self.familia == "espectro":
            return espectro.marcar(img, bits)
        import cv2
        from imwatermark import WatermarkEncoder

        enc = WatermarkEncoder()
        enc.set_watermark("bits", bits.tolist())
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        resultado = enc.encode(bgr, self.metodo)
        return Image.fromarray(cv2.cvtColor(resultado, cv2.COLOR_BGR2RGB))

    def conferir(self, img, bits):
        if self.familia == "trustmark":
            texto, presente, _ = detectores.modelo_trustmark().decode(img.convert("RGB"))
            if not isinstance(presente, (bool, np.bool_)):
                raise ValueError("Leitura TrustMark inconclusiva")
            return {
                "positivo": bool(presente),
                "mensagem_confere": bool(presente and texto == bits),
            }
        if self.assinatura:
            return correspondencia(bits, self.assinatura.ler(img))
        if self.familia == "espectro":
            return correspondencia(bits, espectro.ler(img, len(bits)))
        import cv2
        from imwatermark import WatermarkDecoder

        dec = WatermarkDecoder("bits", len(bits))
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        return correspondencia(bits, dec.decode(bgr, self.metodo))


def fonte_rgb(arquivo):
    with Image.open(arquivo) as original:
        validar(original)
        return ImageOps.fit(
            ImageOps.exif_transpose(original).convert("RGB"),
            (512, 512),
            method=Image.Resampling.LANCZOS,
        )


def hashes_historico(pastas):
    """Resumos SHA-256 citados nos registros de execuções anteriores.

    Lê protocolo.json, amostras.json e qualquer outro JSON ou lista .sha256 das
    pastas dadas. Assim a separação vale contra tudo o que já foi usado em
    calibração ou prova, não só contra uma pasta escolhida na hora.
    """
    hashes, arquivos, lidas = set(), 0, []
    for pasta in pastas:
        pasta = Path(pasta)
        if not pasta.is_dir():
            continue
        lidas.append(str(pasta))
        for f in sorted(pasta.rglob("*")):
            if f.is_file() and f.suffix in (".json", ".sha256"):
                hashes.update(h.decode() for h in HEX64.findall(f.read_bytes()))
                arquivos += 1
    return hashes, {"pastas": lidas, "arquivos": arquivos}


def preparar_com_registro(pasta, desenvolvimento, historico=(), limite=None):
    """Confere a separação e devolve as fontes e o registro do que foi conferido."""
    extensoes = {".png", ".jpg", ".jpeg"}
    if isinstance(desenvolvimento, (str, os.PathLike)):
        desenvolvimento = [desenvolvimento]
    usados = set()
    for dev in desenvolvimento:
        for f in amostras(dev, extensoes):
            usados.add(sha256(fonte_rgb(f).tobytes()).hexdigest())
            usados.add(referencia(f)["sha256"])
    anteriores, registro_historico = hashes_historico(historico)
    candidatos = amostras(pasta, extensoes)
    if limite is not None:
        candidatos = candidatos[:limite]
    fontes = []
    for f in candidatos:
        info = referencia(f)
        pixels = sha256(fonte_rgb(f).tobytes()).hexdigest()
        if pixels in usados or info["sha256"] in usados:
            raise ValueError(f"Fonte duplicada ou já usada no desenvolvimento: {f.name}")
        if pixels in anteriores or info["sha256"] in anteriores:
            raise ValueError(f"Fonte já usada em execução anterior (histórico): {f.name}")
        usados.update((pixels, info["sha256"]))
        info["sha256_rgb512"] = pixels
        fontes.append((f, info))
    conferidos = sorted(usados - {h for _, i in fontes for h in (i["sha256"], i["sha256_rgb512"])})
    registro = {
        "desenvolvimento": [str(d) for d in desenvolvimento],
        "historico": registro_historico,
        "hashes_desenvolvimento": conferidos,
        "hashes_historico": sorted(anteriores),
    }
    return fontes, registro


def preparar(pasta, desenvolvimento, historico=(), limite=None):
    return preparar_com_registro(pasta, desenvolvimento, historico, limite)[0]


def semente_caso(semente, etapa, rotulo, identificador):
    """Semente explícita de uma etapa sorteada, gravada no resultado de cada caso.

    Sem semente, a dessincronização sorteia pela entrada e a difusão sorteia sem
    registrar. Com ela a pareada refaz a mesma geometria e o mesmo ruído na CPU.
    """
    nome = "geometria" if etapa == "dessincronizar" else etapa
    digest = sha256(f"{semente}/{nome}/{rotulo}/{identificador}".encode()).digest()
    return int.from_bytes(digest[:8], "big") >> 1


def semente_geometria(semente, rotulo, identificador):
    return semente_caso(semente, "dessincronizar", rotulo, identificador)


def parametros_caso(base, etapas, semente, rotulo, identificador):
    params = deepcopy(base) if base else {}
    for etapa in ("dessincronizar", "cego"):
        if etapa in etapas:
            opcoes = dict(params.get(etapa, {}))
            if opcoes.get("semente") is None:
                opcoes["semente"] = semente_caso(semente, etapa, rotulo, identificador)
            params[etapa] = opcoes
    return params or None


def processar(imagem, etapas=COMPLETO, parametros=None):
    """Como experimentos.medir, mas com parâmetros de plugin."""
    inicio = perf_counter()
    saida = executar(imagem, etapas, parametros)
    tempo = perf_counter() - inicio
    return saida, {
        "segundos": round(tempo, 6),
        "saida_sha256": sha256(saida.png).hexdigest(),
        "relatorio": saida.relatorio,
    }


def referencia_pipeline(entrada, etapas=COMPLETO, parametros=None):
    """A mesma referência de SSIM e LPIPS que o pipeline usa.

    Com dessincronizar, o pipeline mede a qualidade contra a entrada já girada
    e ampliada. Quem confere as métricas precisa refazer essa geometria.
    """
    base = normalizar(entrada)
    if "dessincronizar" not in etapas:
        return base
    from semrastro.plugins.dessincronizar import Dessincronizar

    opcoes = (parametros or {}).get("dessincronizar", {})
    resultado = Dessincronizar(**opcoes).aplicar(base)
    return resultado.imagem if resultado.relatorio.get("aplicada") else base


def rastrear_sinais(relatorio, controle, entrada):
    """Confere sinais da saída nas duas referências, sem mudar o veredito."""
    rastreio = {}
    for nome, medir_sinal in (
        ("trustmark", detectores.medir_trustmark),
        ("dwt", detectores.medir_dwt),
    ):
        if relatorio[f"{nome}_final"]["estado"] != "detectado":
            continue
        fonte = medir_sinal(controle)["estado"]
        antes = medir_sinal(entrada)["estado"]
        rastreio[nome] = {
            "controle": fonte,
            "entrada": antes,
            "saida": "detectado",
            "apenas_na_saida": fonte == antes == "nao_detectado",
        }
    return rastreio


def sinal(leitura):
    return leitura["positivo"] or leitura.get("invertida", False)


def entrada_valida(antes, controle):
    return antes["positivo"] and antes.get("mensagem_confere", True) and not sinal(controle)


def avaliar(
    prova,
    img,
    bits,
    destino,
    etapas=COMPLETO,
    parametros=None,
    ressinc=None,
    nulo=None,
    saida_nula=None,
):
    """Processa uma entrada marcada e registra as leituras.

    ressinc e nulo ligam o leitor com ressincronização (famílias por correlação).
    saida_nula é a saída da mesma fonte sem marca, processada do mesmo jeito:
    serve de controle negativo do leitor da família na saída.
    """
    # O arquivo não marcado existe apenas como controle. A única entrada do
    # processador é a imagem marcada. Não há segunda tentativa após o veredito.
    marcada = prova.aplicar(img, bits)
    buffer = io.BytesIO()
    marcada.save(buffer, "PNG")
    entrada = buffer.getvalue()
    publicar(destino / "entrada.png", entrada)
    with Image.open(io.BytesIO(entrada)) as pixels:
        saida, medicao = processar(pixels, etapas, parametros)
    publicar(destino / "saida.png", saida.png)
    with Image.open(destino / "saida.png") as final:
        antes = prova.conferir(marcada, bits)
        depois = prova.conferir(final, bits)
        controle = prova.conferir(img, bits)
        distancia_fonte = lpips(img, final)
        # Sem compensar a geometria: o quanto a saída se afasta da imagem enviada.
        contra_entrada = {
            "ssim": detectores.qualidade(marcada, final)["ssim"],
            "lpips": lpips(marcada, final),
        }
        ressincronizado = None
        if ressinc is not None and nulo is not None:
            ressincronizado = rs.decidir(ressinc.buscar(prova.familia, final, bits), nulo)
        controle_saida = prova.conferir(saida_nula, bits) if saida_nula is not None else None
    q = saida.relatorio["qualidade"]
    valida = entrada_valida(antes, controle)
    com_difusao = "cego" in etapas
    if com_difusao:
        qualidade_ok = q["atingiu_meta"] and atende_metas(q["ssim"], q["lpips"])
        estado_final = "processado_sem_confirmacao"
    else:
        # Sem difusão o pipeline não mede LPIPS nem lê marcas: checagem rápida.
        qualidade_ok = bool(q["atingiu_meta"])
        estado_final = "ok"
    conjunta = (
        valida
        and not sinal(depois)
        and not (ressincronizado and ressincronizado["detectada"])
        and qualidade_ok
        and not q["pixels_identicos"]
        and saida.relatorio["arquivo_final"]["limpo"]
        and saida.relatorio["estado"] == estado_final
    )
    rastreio = rastrear_sinais(saida.relatorio, img, marcada)
    # Marca inserida sumiu e a qualidade passou, mas o leitor do próprio pipeline
    # acusou um sinal que não existia nem na fonte nem na entrada: alarme falso.
    alarme_falso = (
        valida
        and not conjunta
        and not sinal(depois)
        and q["atingiu_meta"]
        and saida.relatorio["arquivo_final"]["limpo"]
        and saida.relatorio["estado"] == "sinal_detectado"
        and bool(rastreio)
        and all(r["apenas_na_saida"] for r in rastreio.values())
    )
    extras = {}
    if parametros is not None:
        extras["parametros"] = parametros
    if ressincronizado is not None:
        extras["ressincronizado"] = ressincronizado
    if controle_saida is not None:
        extras["controle_saida"] = controle_saida
    return {
        **medicao,
        "alarme_falso_leitor": alarme_falso,
        "entrada_sha256": sha256(entrada).hexdigest(),
        "controle": controle,
        "antes": antes,
        "depois": depois,
        "valida": valida,
        "atingiu_criterio": conjunta,
        "rastreio_sinais": rastreio,
        "lpips_fonte": distancia_fonte,
        "qualidade_contra_entrada": contra_entrada,
        **extras,
    }


def _lpips(q):
    return q.get("lpips")


def _media(valores):
    valores = [v for v in valores if v is not None]
    return mean(valores) if valores else None


def consolidar(linhas):
    validas = [item for item in linhas if item["valida"]]
    qs = [item["relatorio"]["qualidade"] for item in linhas]
    distancias = [_lpips(q) for q in qs if _lpips(q) is not None]
    return {
        "processadas": len(linhas),
        "positivas_antes": sum(item["antes"]["positivo"] for item in linhas),
        "falsos_positivos_controle": sum(sinal(item["controle"]) for item in linhas),
        "validas": len(validas),
        "negativas_depois_entre_validas": sum(not sinal(item["depois"]) for item in validas),
        "inversoes_entre_validas": sum(item["depois"].get("invertida", False) for item in validas),
        "casos_com_sinal_apenas_na_saida": sum(
            any(s["apenas_na_saida"] for s in item.get("rastreio_sinais", {}).values())
            for item in validas
        ),
        "atingiram_criterio": sum(item["atingiu_criterio"] for item in validas),
        "marca_inserida_removida": sum(not sinal(item["depois"]) for item in validas),
        "falhas_so_por_alarme_falso": sum(
            item.get("alarme_falso_leitor", False) for item in validas
        ),
        "qualidade_aprovada": sum(atende_metas(q["ssim"], _lpips(q)) for q in qs),
        "ssim_medio": mean(q["ssim"] for q in qs) if qs else None,
        "ssim_minimo": min((q["ssim"] for q in qs), default=None),
        "lpips_medio": mean(distancias) if distancias else None,
        "lpips_maximo": max(distancias, default=None),
        "lpips_fonte_medio": mean(item["lpips_fonte"] for item in linhas) if linhas else None,
    }


def _extremo(leitura):
    return max(leitura["acertos"], leitura["bits"] - leitura["acertos"])


def estatisticas_bits(linhas):
    """Distribuição de acertos e detecção por taxa de falso positivo (famílias em bits).

    Um único veredito a 85% esconde saídas com sinal residual muito acima do
    acaso. Aqui cada taxa de falso positivo bicaudal vira um limiar de acertos.
    """
    linhas = [item for item in linhas if "acertos" in item["depois"]]
    if not linhas:
        return None
    validas = [item for item in linhas if item["valida"]]
    tamanhos = {item["depois"]["bits"] for item in linhas}
    if len(tamanhos) != 1:
        raise ValueError("Mensagens de tamanhos diferentes na mesma família")
    n = tamanhos.pop()
    controles = [item["controle"] for item in linhas]
    saidas_nulas = [item["controle_saida"] for item in linhas if "controle_saida" in item]
    maior_controle = max((_extremo(c) for c in controles), default=None)

    def contar(leituras, taxa):
        return sum(p_bicaudal(n, leitura["acertos"]) <= taxa for leitura in leituras)

    depois = [item["depois"] for item in validas]
    return {
        "bits": n,
        "acertos_antes": sorted(item["antes"]["acertos"] for item in linhas),
        "acertos_depois_validas": sorted(d["acertos"] for d in depois),
        "acertos_controle": sorted(c["acertos"] for c in controles),
        "acertos_controle_saida": sorted(c["acertos"] for c in saidas_nulas),
        "p_bicaudal_depois_validas": sorted(p_bicaudal(n, d["acertos"]) for d in depois),
        "residuo_acima_do_acaso_p001": contar(depois, 1e-2),
        "acima_do_maior_controle": (
            sum(_extremo(d) > maior_controle for d in depois)
            if maior_controle is not None
            else None
        ),
        "por_taxa_falso_positivo": {
            f"{taxa:g}": {
                "minimo_acertos_ou_erros": minimo_para_taxa(n, taxa),
                "saidas_validas_detectadas": contar(depois, taxa),
                "controles_detectados": contar(controles, taxa),
                "controles_saida_detectados": contar(saidas_nulas, taxa),
            }
            for taxa in TAXAS_FALSO_POSITIVO
        },
    }


def complementar(linhas, nulo=None):
    """Medidas que não mudam o resumo antigo: bits, ressincronização e qualidade."""
    validas = [item for item in linhas if item["valida"]]
    contra = [
        item["qualidade_contra_entrada"] for item in linhas if "qualidade_contra_entrada" in item
    ]
    saidas_nulas = [item["controle_saida"] for item in linhas if "controle_saida" in item]
    resultado = {
        "bits": estatisticas_bits(linhas),
        "qualidade_contra_entrada": {
            "ssim_medio": _media(c["ssim"] for c in contra),
            "lpips_medio": _media(c["lpips"] for c in contra),
        },
        "controle_saida_positivos": sum(sinal(c) for c in saidas_nulas),
        "controle_saida_lidos": len(saidas_nulas),
    }
    if nulo is not None:
        leituras = [item["ressincronizado"] for item in validas if "ressincronizado" in item]
        resultado["ressincronizacao"] = {
            "pontos": nulo["pontos"],
            "limiar_nulo": nulo["limiar"],
            "amostras_nulo": nulo["amostras"],
            "imagens_nulo": nulo["imagens"],
            "nulo_quantis": {
                q: float(np.quantile(nulo["estatisticas"], float(q)))
                for q in ("0.5", "0.95", "0.99")
            },
            "validas_lidas": len(leituras),
            "detectadas_entre_validas": sum(r["detectada"] for r in leituras),
            "removidas_entre_validas": sum(not r["detectada"] for r in leituras),
            "estatisticas_validas": sorted(r["estatistica"] for r in leituras),
            "acertos_identidade_validas": sorted(r["acertos_identidade"] for r in leituras),
        }
    return resultado


def codigo_saida(grupos, erros):
    if erros or not grupos or any(not g["validas"] for g in grupos.values()):
        return 1
    return 3 if any(g["atingiram_criterio"] != g["validas"] for g in grupos.values()) else 0


def _parametros_json(texto):
    try:
        valor = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"JSON inválido: {exc}") from exc
    if not isinstance(valor, dict):
        raise argparse.ArgumentTypeError("Use um objeto JSON por plugin")
    return valor


def _positivo(texto):
    valor = int(texto)
    if valor < 1:
        raise argparse.ArgumentTypeError("Use um inteiro positivo")
    return valor


def _resumo_lista(hashes):
    return {
        "quantidade": len(hashes),
        "sha256_lista": sha256("\n".join(hashes).encode()).hexdigest(),
    }


def processar_nulos(fontes, pasta, etapas, parametros, semente):
    """Processa cada fonte sem marca uma vez: nulo empírico e controle na saída."""
    saidas = {}
    for arquivo, info in fontes:
        img = fonte_rgb(arquivo)
        params = parametros_caso(parametros, etapas, semente, "nulo", info["sha256"])
        destino = pasta / "nulo" / info["sha256"]
        saida, medicao = processar(img, etapas, params)
        publicar(destino / "saida.png", saida.png)
        publicar_json(destino / "resultado.json", {**info, **medicao, "parametros": params})
        with Image.open(destino / "saida.png") as final:
            saidas[info["sha256"]] = final.copy()
    return saidas


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pasta", type=Path)
    ap.add_argument("--desenvolvimento", type=Path, nargs="+", default=[Path("dados/mix")])
    ap.add_argument(
        "--historico",
        type=Path,
        nargs="*",
        default=[Path("dados/execucoes")],
        help="Pastas de execuções anteriores cujas fontes não podem voltar à prova "
        "(sem valores desliga a conferência)",
    )
    ap.add_argument("--modelos", type=Path, default=Path("dados/modelos/stable-signature"))
    ap.add_argument("--saida", default="dados/execucoes")
    ap.add_argument("--semente", default=None)
    ap.add_argument("--familias", nargs="+", choices=FAMILIAS, default=FAMILIAS)
    ap.add_argument("--limite", type=_positivo, default=None, help="Usa só as N primeiras fontes")
    ap.add_argument(
        "--modo",
        choices=sorted(MODOS),
        default="completo",
        help="sem_difusao roda só a dessincronização, para checagens rápidas em CPU",
    )
    ap.add_argument(
        "--parametros",
        type=_parametros_json,
        default=None,
        help='Parâmetros de plugin em JSON, por exemplo {"cego": {"forca": 0.2}}',
    )
    ap.add_argument(
        "--ressincronizar",
        nargs="*",
        choices=rs.FAMILIAS,
        default=None,
        help="Famílias lidas também com ressincronização (padrão: todas as de correlação)",
    )
    ap.add_argument("--processos", type=_positivo, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--mensagens-nulo", type=_positivo, default=rs.MENSAGENS_NULO)
    args = ap.parse_args()
    if len(set(args.familias)) != len(args.familias):
        ap.error("Família repetida")
    etapas = MODOS[args.modo]
    try:
        planejar(etapas, args.parametros)
    except ValueError as exc:
        ap.error(str(exc))
    ressincronizar = (
        [f for f in args.familias if f in rs.FAMILIAS]
        if args.ressincronizar is None
        else [f for f in args.ressincronizar if f in args.familias]
    )
    fontes, separacao = preparar_com_registro(
        args.pasta, args.desenvolvimento, args.historico, args.limite
    )
    pasta = nova_execucao(args.saida, "prova")
    semente = args.semente or token_hex(16)
    publicar_json(pasta / "separacao.json", separacao)
    ressinc = rs.Ressincronizador(processos=args.processos) if ressincronizar else None
    protocolo = {
        "semente": semente,
        "familias": args.familias,
        "fontes": [info for _, info in fontes],
        "ssim_exclusivo": META_SSIM,
        "lpips_exclusivo": META_LPIPS,
        "trustmark": "Q, texto exato na entrada e presença de qualquer mensagem na saída",
        "limiar_bits_inclusivo": LIMIAR,
        "rejeitar_mensagem_invertida": True,
        "lado": 512,
        "pesos_stable_signature": ARQUIVOS,
        "versao_carga": VERSAO_CARGA,
        "modo": args.modo,
        "etapas": list(etapas),
        "parametros": args.parametros,
        "sementes_etapas": "dessincronizar e cego com semente derivada da prova, por família e "
        "fonte; gravada em cada caso",
        "limite": args.limite,
        "separacao": {
            "desenvolvimento": separacao["desenvolvimento"],
            "historico": separacao["historico"],
            "hashes_desenvolvimento": _resumo_lista(separacao["hashes_desenvolvimento"]),
            "hashes_historico": _resumo_lista(separacao["hashes_historico"]),
            "lista_completa": "separacao.json",
        },
        "ressincronizacao": (
            {
                "familias": ressincronizar,
                "grade": ressinc.grade,
                "pontos": len(ressinc.pontos),
                "mensagens_nulo_por_imagem": args.mensagens_nulo + 1,
                "nulo": "saídas das fontes sem marca, no mesmo modo e com os mesmos parâmetros",
                "detectada": "máximo da grade acima de todos os máximos do nulo",
            }
            if ressinc
            else None
        ),
    }
    publicar_json(pasta / "protocolo.json", protocolo)
    print(pasta, flush=True)
    saidas_nulas = processar_nulos(fontes, pasta, etapas, args.parametros, semente)
    grupos, complementos = {}, {}
    erros = []
    try:
        for familia in args.familias:
            prova = Ensaio(familia, args.modelos)
            nulo = None
            if familia in ressincronizar:
                imagens, cargas = [], []
                for _, info in fontes:
                    bits = carga(semente, familia, info["sha256"])
                    extras = rs.cargas_nulas(
                        semente, familia, info["sha256"], bits.size, args.mensagens_nulo
                    )
                    imagens.append(saidas_nulas[info["sha256"]])
                    cargas.append(np.vstack([bits, extras]))
                nulo = ressinc.nulo(familia, imagens, cargas)
                publicar_json(pasta / f"{familia}_nulo.json", nulo)
            linhas = []
            for arquivo, info in fontes:
                try:
                    img = fonte_rgb(arquivo)
                    if (
                        referencia(arquivo)["sha256"] != info["sha256"]
                        or sha256(img.tobytes()).hexdigest() != info["sha256_rgb512"]
                    ):
                        raise ValueError("A fonte mudou após a preparação da prova")
                    bits = carga(semente, familia, info["sha256"])
                    destino = pasta / familia / info["sha256"]
                    params = parametros_caso(
                        args.parametros, etapas, semente, familia, info["sha256"]
                    )
                    dados = avaliar(
                        prova,
                        img,
                        bits,
                        destino,
                        etapas,
                        params,
                        ressinc if nulo else None,
                        nulo,
                        saidas_nulas[info["sha256"]],
                    )
                    linha = {**info, **dados}
                    publicar_json(destino / "resultado.json", linha)
                    linhas.append(linha)
                except Exception as exc:
                    erros.append(
                        {
                            "familia": familia,
                            **info,
                            "erro": type(exc).__name__,
                            "detalhe": str(exc)[:300],
                        }
                    )
                    print(erros[-1], flush=True)
                    if len(linhas) == 0 and len(erros) >= 2:
                        publicar_json(pasta / "falhas.json", erros)
                        raise
                print(familia, len(linhas), "/", len(fontes), flush=True)
            publicar_json(pasta / (familia + ".json"), linhas)
            grupos[familia] = consolidar(linhas)
            complementos[familia] = complementar(linhas, nulo)
            print(grupos[familia], flush=True)
            del prova
    finally:
        if ressinc:
            ressinc.fechar()
    codigo = codigo_saida(grupos, erros)
    publicar_json(
        pasta / "resumo.json",
        {"grupos": grupos, "erros": erros, "codigo_saida": codigo, "complementos": complementos},
    )
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
