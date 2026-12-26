"""Repete em CPU uma prova CUDA, usando os mesmos PNGs de entrada."""

import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from multiprocessing import get_context
from pathlib import Path

from PIL import Image

from semrastro import detectores
from semrastro.arquivos import publicar, publicar_json
from semrastro.experimentos import amostras, nova_execucao, referencia
from semrastro.percepcao import META_LPIPS, META_SSIM, REDE, atende_metas, lpips
from semrastro.pipeline import CEGO, COMPLETO
from semrastro.plugins.garantido import Cego

from . import ressincronizar as rs
from .assinatura import ARQUIVOS
from .prova import (
    FAMILIAS,
    LIMIAR,
    Ensaio,
    carga,
    codigo_saida,
    consolidar,
    entrada_valida,
    fonte_rgb,
    processar,
    referencia_pipeline,
    sinal,
)


def _ler(caminho):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _exigir(condicao, mensagem):
    if not condicao:
        raise ValueError(mensagem)


def _png(caminho, esperado):
    dados = caminho.read_bytes()
    _exigir(sha256(dados).hexdigest() == esperado, f"PNG alterado em {caminho}")
    with Image.open(BytesIO(dados), formats=["PNG"]) as img:
        _exigir(
            img.size == (512, 512) and img.mode == "RGB" and not img.is_animated, "PNG incompatível"
        )
        return img.copy()


@dataclass(frozen=True)
class Caso:
    familia: str
    fonte: Path
    pasta: Path
    registro: dict
    etapas: tuple = COMPLETO
    # Provas antigas não gravavam parâmetros: a geometria vinha do conteúdo da entrada.
    parametros: dict | None = field(default=None)

    def referencia(self):
        """Referência de qualidade do pipeline: a entrada com a mesma geometria."""
        return referencia_pipeline(self.entrada(), self.etapas, self.parametros)

    def entrada(self):
        return _png(self.pasta / "entrada.png", self.registro["entrada_sha256"])

    def saida_cuda(self):
        return _png(self.pasta / "saida.png", self.registro["saida_sha256"])


def _protocolo(protocolo):
    familias = protocolo["familias"]
    _exigir(
        familias and len(set(familias)) == len(familias) and set(familias) <= set(FAMILIAS),
        "Famílias inválidas",
    )
    _exigir(
        protocolo["semente"]
        and protocolo["lado"] == 512
        and protocolo["ssim_exclusivo"] == META_SSIM
        and protocolo["lpips_exclusivo"] == META_LPIPS
        and protocolo["limiar_bits_inclusivo"] == LIMIAR
        and protocolo["rejeitar_mensagem_invertida"] is True
        and protocolo["pesos_stable_signature"] == ARQUIVOS,
        "Protocolo incompatível",
    )
    _exigir(
        tuple(protocolo.get("etapas", COMPLETO)) in (COMPLETO, CEGO)
        and protocolo.get("versao_carga", 1) in (1, 2),
        "A pareada compara a difusão: use uma prova no modo completo ou cego",
    )
    fontes = protocolo["fontes"]
    for chave in ("arquivo", "sha256", "sha256_rgb512"):
        _exigir(
            fontes and len({r[chave] for r in fontes}) == len(fontes),
            "Fontes ausentes ou duplicadas",
        )


def carregar(prova, fontes):
    protocolo, resumo = _ler(prova / "protocolo.json"), _ler(prova / "resumo.json")
    _protocolo(protocolo)
    _exigir(not resumo["erros"], "A prova contém erros")
    arquivos = {f.name: f for f in amostras(fontes, {".jpg", ".jpeg", ".png"})}
    _exigir(
        set(arquivos) == {r["arquivo"] for r in protocolo["fontes"]}, "Lista de fontes divergente"
    )
    casos, grupos = [], {}
    entradas = set()
    for familia in protocolo["familias"]:
        linhas = _ler(prova / f"{familia}.json")
        _exigir(len(linhas) == len(arquivos), f"Família incompleta em {familia}")
        for linha, info in zip(linhas, protocolo["fontes"], strict=True):
            fonte = arquivos[info["arquivo"]]
            _exigir(
                referencia(fonte)["sha256"] == info["sha256"]
                and all(linha[k] == info[k] for k in ("arquivo", "sha256", "sha256_rgb512")),
                "Fonte divergente",
            )
            pasta = prova / familia / info["sha256"]
            _exigir(linha == _ler(pasta / "resultado.json"), "Resultado individual divergente")
            _exigir(linha["entrada_sha256"] not in entradas, "Entrada repetida")
            entradas.add(linha["entrada_sha256"])
            casos.append(
                Caso(
                    familia,
                    fonte,
                    pasta,
                    linha,
                    tuple(protocolo.get("etapas", COMPLETO)),
                    linha.get("parametros"),
                )
            )
        grupos[familia] = consolidar(linhas)
    _exigir(
        grupos == resumo["grupos"] and resumo["codigo_saida"] == codigo_saida(grupos, []),
        "Resumo divergente",
    )
    return protocolo, casos


def _iniciar_cpu(threads):
    # Os processos nascem por spawn e não herdam modelos ou contexto CUDA.
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    import cv2
    import torch

    _exigir(not torch.cuda.is_available(), "CUDA ativa no processo de CPU")
    torch.set_num_threads(threads)
    cv2.setNumThreads(1)


def _processar_cpu(caso, destino):
    marcada = caso.entrada()
    gpu = caso.saida_cuda()
    resultado, medicao = processar(marcada, caso.etapas, caso.parametros)
    publicar(destino / "saida.png", resultado.png)
    cpu = _png(destino / "saida.png", medicao["saida_sha256"])
    # A mesma referência do pipeline: com dessincronizar, a entrada já girada.
    ref = caso.referencia()
    medicao.update(
        entrada_sha256=caso.registro["entrada_sha256"],
        lpips_cpu={"cpu": lpips(ref, cpu), "cuda": lpips(ref, gpu)},
    )
    publicar_json(destino / "resultado.json", medicao)
    return medicao


def _reler(img):
    import torch

    anterior = torch.get_num_threads()
    leituras = {}
    try:
        for chave, dispositivo, threads in (
            ("cuda", None, 2),
            ("cpu1", "cpu", 1),
            ("cpu4", "cpu", 4),
            ("cpu2", "cpu", 2),
        ):
            torch.set_num_threads(threads)
            modelo = detectores.modelo_trustmark(dispositivo)
            _exigir(
                str(modelo.device) == (dispositivo or "cuda"), "Dispositivo do leitor divergente"
            )
            leituras[chave] = [detectores._presenca(modelo, img) for _ in range(3)]
    finally:
        torch.set_num_threads(anterior)
    return leituras


def _conferir(
    entrada,
    saida,
    medida,
    lp_cpu,
    dispositivo,
    prova,
    bits,
    referencia=None,
    ressinc=None,
    parametros=None,
):
    """Confere o relatório contra medidas refeitas.

    referencia é a imagem contra a qual o pipeline mediu SSIM e LPIPS (com
    dessincronizar, a entrada já girada). Sem ela, vale a própria entrada.
    ressinc, quando dado, é (Ressincronizador, limiar do nulo gravado na prova)
    e reprova a saída cuja busca em grade supera esse limiar. parametros são
    os do caso, gravados na prova (por exemplo a semente da difusão).
    """
    referencia = entrada if referencia is None else referencia
    rel = medida["relatorio"]
    q = rel["qualidade"]
    etapa = next((e for e in rel["etapas"] if e["plugin"] == "cego"), {})
    _exigir(
        tuple(e["plugin"] for e in rel["etapas"]) in (COMPLETO, CEGO)
        and etapa["versao"] == Cego.versao
        and etapa["parametros"] == {**Cego.parametros, **(parametros or {}).get("cego", {})}
        and q["rede_lpips"] == REDE,
        "Modo ou versão divergente",
    )
    ssim = detectores.qualidade(referencia, saida)["ssim"]
    lp_gpu = lpips(referencia, saida)
    local = lp_cpu if dispositivo == "cpu" else lp_gpu
    _exigir(
        abs(q["ssim"] - ssim) < 1e-9
        and abs(q["lpips"] - local) < 1e-5
        and q["atingiu_meta"] == atende_metas(q["ssim"], q["lpips"]),
        "Métricas divergentes",
    )
    qualidade = (
        all(atende_metas(ssim, v) for v in [lp_cpu, lp_gpu, q["lpips"]]) and q["atingiu_meta"]
    )
    leitores = rel["trustmark_final"]["leituras"]
    _exigir(
        set(leitores) == ({"cpu"} if dispositivo == "cpu" else {"cpu", "cuda"})
        and all(isinstance(v, bool) for v in leitores.values())
        and rel["trustmark_final"]["estado"]
        == ("detectado" if any(leitores.values()) else "nao_detectado"),
        "Leitura TrustMark incompleta",
    )
    dwt = detectores.medir_dwt(saida)
    _exigir(
        dwt["estado"] in ("nao_detectado", "detectado")
        and dwt["estado"] == rel["dwt_final"]["estado"],
        "Leitura DWT inconclusiva ou divergente",
    )
    depois = prova.conferir(saida, bits)
    ressincronizado = None
    if ressinc is not None:
        leitor, limiar = ressinc
        ressincronizado = leitor.buscar(prova.familia, saida, bits)
        ressincronizado.update(
            limiar_nulo=limiar, detectada=ressincronizado["estatistica"] > limiar
        )
    leituras = _reler(saida)
    tm_cpu = leitores["cpu"] or any(any(v) for k, v in leituras.items() if k.startswith("cpu"))
    tm_gpu = leitores.get("cuda", False) or any(leituras["cuda"])
    mudou = entrada.tobytes() != saida.tobytes()
    _exigir(mudou == (not q["pixels_identicos"]), "Comparação de pixels divergente")
    aprovado = (
        qualidade
        and mudou
        and rel["arquivo_final"]["limpo"]
        and rel["estado"] == "processado_sem_confirmacao"
        and not sinal(depois)
        and not (ressincronizado and ressincronizado["detectada"])
        and not tm_cpu
        and not tm_gpu
        and dwt["estado"] == "nao_detectado"
    )
    return dict(
        processamento=dispositivo,
        sha256_saida=medida["saida_sha256"],
        depois=depois,
        ressincronizado=ressincronizado,
        releituras=leituras,
        trustmark_cpu=tm_cpu,
        trustmark_gpu=tm_gpu,
        dwt=dwt["estado"] == "detectado",
        bits_dwt_pct=dwt["bits_ok_pct"],
        ssim=q["ssim"],
        lpips=q["lpips"],
        ssim_conferencia=ssim,
        lpips_conferencia_cpu=lp_cpu,
        lpips_conferencia_gpu=lp_gpu,
        qualidade=qualidade,
        estado=rel["estado"],
        segundos=medida["segundos"],
        perfil=etapa["perfil"],
        aprovada=aprovado,
    )


def _mesma_leitura(nova, registrada):
    """Leituras novas podem ter campos a mais (valores-p) do que provas antigas."""
    return set(registrada) <= set(nova) and all(nova[k] == v for k, v in registrada.items())


def conferir(caso, destino, cpu, ensaio, semente, versao_carga=1, leitor=None):
    gpu = caso.registro
    original = fonte_rgb(caso.fonte)
    _exigir(
        referencia(caso.fonte)["sha256"] == gpu["sha256"]
        and sha256(original.tobytes()).hexdigest() == gpu["sha256_rgb512"],
        "Fonte alterada",
    )
    bits = carga(semente, caso.familia, gpu["sha256"], versao_carga)
    entrada = caso.entrada()
    referencia_q = caso.referencia()
    controle = ensaio.conferir(original, bits)
    antes = ensaio.conferir(entrada, bits)
    _exigir(
        _mesma_leitura(antes, gpu["antes"]) and _mesma_leitura(controle, gpu["controle"]),
        "Controles divergentes",
    )
    registrado = gpu.get("ressincronizado")
    ressinc = None
    if registrado is not None:
        _exigir(leitor is not None, "A prova usou ressincronização: informe a grade")
        ressinc = (leitor, registrado["limiar_nulo"])
    valida = entrada_valida(antes, controle)
    _exigir(valida == gpu["valida"], "Validade da entrada divergente")
    _exigir(cpu["entrada_sha256"] == gpu["entrada_sha256"], "O par usa entradas diferentes")
    par = dict(
        familia=caso.familia,
        arquivo=caso.fonte.name,
        sha256_entrada=gpu["entrada_sha256"],
        sha256_fonte=gpu["sha256"],
        controle=controle,
        antes=antes,
        valida=valida,
    )
    for dispositivo, medida, pasta in [("cpu", cpu, destino), ("cuda", gpu, caso.pasta)]:
        caminho = pasta / "saida.png"
        saida = _png(caminho, medida["saida_sha256"])
        _exigir(
            detectores.verificar_arquivo(caminho.read_bytes())["limpo"], "PNG de saída inválido"
        )
        item = _conferir(
            entrada,
            saida,
            medida,
            cpu["lpips_cpu"][dispositivo],
            dispositivo,
            ensaio,
            bits,
            referencia_q,
            ressinc,
            caso.parametros,
        )
        item["aprovada"] = item["aprovada"] and valida
        if dispositivo == "cuda":
            _exigir(
                _mesma_leitura(item["depois"], gpu["depois"]), "Releitura da família divergente"
            )
            if registrado is not None:
                _exigir(
                    item["ressincronizado"]["estatistica"] == registrado["estatistica"],
                    "Ressincronização divergente",
                )
            item["aprovada"] = item["aprovada"] and gpu["atingiu_criterio"]
        par[dispositivo] = item
    par["aprovada"] = par["cpu"]["aprovada"] and par["cuda"]["aprovada"]
    publicar_json(destino / "par.json", par)
    return par


def resumo_pares(pares, familias):
    grupos = {}
    for familia in familias:
        itens = [p for p in pares if p["familia"] == familia]
        validas = [p for p in itens if p["valida"]]
        grupos[familia] = {
            "processadas": len(itens),
            "validas": len(validas),
            "cpu": sum(p["cpu"]["aprovada"] for p in validas),
            "cuda": sum(p["cuda"]["aprovada"] for p in validas),
            "atingiram_criterio": sum(
                p["cpu"]["aprovada"] and p["cuda"]["aprovada"] for p in validas
            ),
        }
    return {"grupos": grupos, "codigo_saida": codigo_saida(grupos, [])}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("prova", type=Path, help="Execução CUDA de bateria.prova")
    ap.add_argument("fontes", type=Path, help="Pasta original das fontes de prova")
    ap.add_argument("--modelos", type=Path, default=Path("dados/modelos/stable-signature"))
    ap.add_argument("--saida", type=Path, default=Path("dados/execucoes"))
    ap.add_argument("--processos", type=int, default=1)
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()
    if min(args.processos, args.threads) < 1:
        ap.error("Use quantidades positivas para processos e threads")
    import torch

    if not torch.cuda.is_available():
        ap.error("A conferência pareada requer CUDA")
    protocolo, casos = carregar(args.prova, args.fontes)
    pasta = nova_execucao(args.saida, "pareada")
    print(pasta, flush=True)
    programas = _ler(pasta / "ambiente.json")["fontes"]
    esperado = _ler(args.prova / "ambiente.json")["fontes"]
    _exigir(
        programas == esperado,
        "Código diferente da prova",
    )
    publicar_json(
        pasta / "configuracao.json",
        dict(
            prova=str(args.prova),
            processos=args.processos,
            threads=args.threads,
            protocolo=protocolo,
        ),
    )
    config_rs = protocolo.get("ressincronizacao")
    leitor = rs.Ressincronizador(config_rs["grade"], args.processos) if config_rs else None
    versao_carga = protocolo.get("versao_carga", 1)
    pares = []
    with ProcessPoolExecutor(
        max_workers=args.processos,
        mp_context=get_context("spawn"),
        initializer=_iniciar_cpu,
        initargs=(args.threads,),
    ) as pool:
        tarefas = []
        for caso in casos:
            destino = pasta / caso.familia / caso.registro["sha256"]
            tarefas.append((caso, destino, pool.submit(_processar_cpu, caso, destino)))
        ensaio = None
        for caso, destino, futuro in tarefas:
            cpu = futuro.result()
            if ensaio is None or ensaio.familia != caso.familia:
                ensaio = Ensaio(caso.familia, args.modelos)
            par = conferir(caso, destino, cpu, ensaio, protocolo["semente"], versao_carga, leitor)
            pares.append(par)
            print(
                len(pares),
                "/",
                len(casos),
                caso.familia,
                caso.fonte.name,
                "excluída" if not par["valida"] else "aprovada" if par["aprovada"] else "pendente",
                flush=True,
            )
    if leitor:
        leitor.fechar()
    resumo = resumo_pares(pares, protocolo["familias"])
    publicar_json(pasta / "pares.json", pares)
    publicar_json(pasta / "resumo.json", resumo)
    print(resumo, flush=True)
    return resumo["codigo_saida"]


if __name__ == "__main__":
    raise SystemExit(main())
