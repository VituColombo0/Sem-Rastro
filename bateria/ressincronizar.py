"""Leitura com ressincronização geométrica para as famílias lidas por correlação.

A etapa dessincronizar gira, amplia e desloca a imagem dentro de uma faixa
publicada. Isso desalinha um leitor ingênuo, mas não apaga o sinal: quem
conhece a faixa pode procurar o alinhamento. Este leitor varre uma grade fixa
de rotação, zoom e deslocamento que cobre a faixa do plugin com margem, desfaz
cada hipótese e guarda a melhor leitura. A grade inclui a identidade, então o
resultado nunca fica abaixo do leitor simples.

A busca testa milhares de hipóteses, e o máximo de acertos cresce só por isso.
Por esse motivo o máximo só vale comparado a um nulo empírico: a mesma busca
feita em saídas de imagens que nunca receberam a marca. Como a grade é fixa,
cada leitura serve para qualquer mensagem, e o nulo pode usar várias mensagens
aleatórias por imagem sem custo extra de leitura.
"""

import math
import os
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from multiprocessing import get_context

import numpy as np
from PIL import Image

from .estatistica import p_bicaudal

FAMILIAS = ("espectro", "dwt_novo", "dwt_dct")
METODOS = {"dwt_novo": "dwtDctSvd", "dwt_dct": "dwtDct"}
# Um pouco além da faixa publicada do plugin, para cobrir arredondamentos e
# pequenas mudanças de configuração.
MARGEM_ANGULO = 0.1
MARGEM_ZOOM = 0.005
MARGEM_DESLOCAMENTO = 0.5
# Passos medidos com a marca espectral em 512 px: o erro residual de meio passo
# ainda deixa ler 30 ou mais bits de 32.
PASSO_ANGULO = 0.05
PASSO_ZOOM = 0.0025
PASSO_DESLOCAMENTO = 1.0
MENSAGENS_NULO = 20


def _faixa(inicio, fim, passo):
    n = int(math.floor((fim - inicio) / passo + 1e-9))
    return [round(inicio + i * passo, 6) for i in range(n + 1)]


def _centrados(limite, passo):
    """Pontos simétricos que cobrem [-limite, limite] com erro de até meio passo."""
    m = max(1, math.ceil(2 * limite / passo - 1e-9))
    return [round((i - (m - 1) / 2) * passo, 6) for i in range(m)]


def grade_publicada(parametros=None):
    """Grade derivada dos parâmetros do plugin dessincronizar, com margem."""
    from semrastro.plugins.dessincronizar import Dessincronizar

    p = {**Dessincronizar.parametros, **(parametros or {})}
    modulos = _faixa(
        max(0.0, p["angulo_min"] - MARGEM_ANGULO), p["angulo_max"] + MARGEM_ANGULO, PASSO_ANGULO
    )
    return {
        "angulos": sorted({s * a for a in modulos for s in (-1, 1)}),
        "zooms": _faixa(
            max(1.0, p["zoom_min"] - MARGEM_ZOOM), p["zoom_max"] + MARGEM_ZOOM, PASSO_ZOOM
        ),
        "deslocamentos": _centrados(
            p["deslocamento_max"] + MARGEM_DESLOCAMENTO, PASSO_DESLOCAMENTO
        ),
    }


def pontos(grade):
    """Lista de hipóteses (ângulo, zoom, dx, dy). A primeira é a identidade."""
    lista = [(0.0, 1.0, 0.0, 0.0)]
    for a in grade["angulos"]:
        for z in grade["zooms"]:
            for dx in grade["deslocamentos"]:
                for dy in grade["deslocamentos"]:
                    if (a, z, dx, dy) != lista[0]:
                        lista.append((float(a), float(z), float(dx), float(dy)))
    return lista


def desfazer(img, angulo, zoom, dx, dy):
    """Inverte a transformação de Dessincronizar.aplicar para os valores dados.

    O plugin leva cada pixel da saída a A·x + c na entrada, com A = R/zoom em
    torno do centro. Aqui cada pixel da imagem realinhada busca A⁻¹·(x - c) na
    saída, num único reamostramento bicúbico.
    """
    w, h = img.size
    t = math.radians(angulo)
    cos, sen = math.cos(t), math.sin(t)
    a, b, d, e = cos / zoom, sen / zoom, -sen / zoom, cos / zoom
    cx, cy = w / 2, h / 2
    c = cx - a * cx - b * cy + dx
    f = cy - d * cx - e * cy + dy
    ia, ib, id_, ie = zoom * cos, -zoom * sen, zoom * sen, zoom * cos
    coef = (ia, ib, -(ia * c + ib * f), id_, ie, -(id_ * c + ie * f))
    return img.transform((w, h), Image.AFFINE, coef, resample=Image.BICUBIC)


def ler(familia, img, nbits):
    """Leitor simples da família, devolvendo bits 0/1."""
    if familia == "espectro":
        from . import espectro

        bits = espectro.ler(img, nbits)
    elif familia in METODOS:
        import cv2
        from imwatermark import WatermarkDecoder

        bgr = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        bits = WatermarkDecoder("bits", nbits).decode(bgr, METODOS[familia])
    else:
        raise ValueError(f"Família sem leitor por correlação: {familia}")
    bits = np.asarray(bits).flatten()
    if bits.size != nbits or not np.isin(bits, [0, 1]).all():
        raise ValueError("Leitura inválida")
    return bits.astype(np.uint8)


def _ler_lote(familia, nbits, pixels, lote):
    img = Image.fromarray(pixels)
    return np.stack([ler(familia, desfazer(img, *p), nbits) for p in lote])


def _iniciar():
    # Leituras só em CPU e com uma thread por processo.
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    try:
        import cv2

        cv2.setNumThreads(1)
    except ImportError:
        pass


def cargas_nulas(semente, familia, identificador, nbits, quantidade=MENSAGENS_NULO):
    """Mensagens aleatórias, independentes da imagem, para engrossar o nulo."""
    digest = sha256(f"{semente}/nulo/{familia}/{identificador}".encode()).digest()
    rng = np.random.default_rng(int.from_bytes(digest[:8], "big"))
    return rng.integers(0, 2, (quantidade, nbits), dtype=np.uint8)


def estatistica(leituras, esperado):
    """Maior número de acertos ou de erros sobre a grade (a inversão conta como sinal)."""
    acertos = np.count_nonzero(leituras == np.asarray(esperado, np.uint8), axis=1)
    n = leituras.shape[1]
    return int(max(acertos.max(), n - acertos.min())), acertos


class Ressincronizador:
    """Executa a busca em grade, opcionalmente em vários processos de CPU."""

    def __init__(self, grade=None, processos=1):
        self.grade = grade or grade_publicada()
        self.pontos = pontos(self.grade)
        self.processos = max(1, int(processos))
        self._pool = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.fechar()

    def fechar(self):
        if self._pool is not None:
            self._pool.shutdown()
            self._pool = None

    def ler_grade(self, familia, img, nbits):
        pixels = np.asarray(img.convert("RGB"))
        if self.processos == 1:
            return _ler_lote(familia, nbits, pixels, self.pontos)
        if self._pool is None:
            self._pool = ProcessPoolExecutor(
                max_workers=self.processos, mp_context=get_context("spawn"), initializer=_iniciar
            )
        tamanho = math.ceil(len(self.pontos) / (self.processos * 4))
        lotes = [self.pontos[i : i + tamanho] for i in range(0, len(self.pontos), tamanho)]
        tarefas = [self._pool.submit(_ler_lote, familia, nbits, pixels, lote) for lote in lotes]
        return np.concatenate([t.result() for t in tarefas])

    def buscar(self, familia, img, esperado):
        esperado = np.asarray(esperado, np.uint8)
        leituras = self.ler_grade(familia, img, esperado.size)
        return self.resumir(leituras, esperado)

    def resumir(self, leituras, esperado):
        valor, acertos = estatistica(leituras, esperado)
        n = leituras.shape[1]
        melhor = int(np.argmax(acertos))
        return {
            "bits": n,
            "pontos": len(self.pontos),
            "acertos_identidade": int(acertos[0]),
            "acertos_max": int(acertos[melhor]),
            "transformacao_max": list(self.pontos[melhor]),
            "erros_max": int(n - acertos.min()),
            "estatistica": valor,
            # Correção de Bonferroni sobre todos os pontos: conservadora, não depende do nulo.
            "p_bonferroni": min(1.0, len(self.pontos) * p_bicaudal(n, valor)),
        }

    def nulo(self, familia, imagens, cargas):
        """Máximos da grade em imagens nunca marcadas, para cada mensagem dada.

        imagens e cargas andam juntas: para cada imagem, uma matriz (m, nbits)
        de mensagens que ela nunca recebeu.
        """
        valores = []
        for img, mensagens in zip(imagens, cargas, strict=True):
            mensagens = np.asarray(mensagens, np.uint8)
            leituras = self.ler_grade(familia, img, mensagens.shape[1])
            valores.extend(estatistica(leituras, m)[0] for m in mensagens)
        if not valores:
            raise ValueError("Nulo empírico sem amostras")
        return {
            "imagens": len(imagens),
            "amostras": len(valores),
            "pontos": len(self.pontos),
            "limiar": max(valores),
            "estatisticas": sorted(valores),
        }


def decidir(leitura, nulo):
    """Detectada quando o máximo da saída supera todos os máximos do nulo."""
    valores = nulo["estatisticas"]
    acima = sum(v >= leitura["estatistica"] for v in valores)
    return {
        **leitura,
        "limiar_nulo": nulo["limiar"],
        "amostras_nulo": nulo["amostras"],
        "p_empirico": (1 + acima) / (1 + len(valores)),
        "detectada": leitura["estatistica"] > nulo["limiar"],
    }
