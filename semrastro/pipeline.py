"""Planejamento comum, aplicação de plugins e produção de um único PNG validado."""

import io
from dataclasses import dataclass

from PIL import Image

from . import detectores
from .imagens import bits_originais, normalizar, secundarias, validar
from .percepcao import META_SSIM, REDE, atende_metas, lpips
from .plugins import carregar_todos

PADRAO = ("ruido_camera", "metadados")
COMPLETO = ("dessincronizar", "cego", "metadados")
CEGO = ("cego", "metadados")  # modo cego sem a etapa geométrica
ALIAS = {"garantido": "cego", "verificado": "cego"}


def parametros_modelo(etapas, modelo):
    if modelo is None:
        return None
    nomes = [plugin.nome for plugin in planejar(etapas) if plugin.nome in ("cego", "regeneracao")]
    if len(nomes) != 1:
        raise ValueError("Modelo só se aplica a cego ou regeneracao")
    return {nomes[0]: {"modelo": modelo}}


@dataclass
class Saida:
    imagem: Image.Image
    relatorio: dict
    png: bytes


class FalhaVerificacao(RuntimeError):
    pass


def planejar(etapas=None, params=None):
    nomes = PADRAO if etapas is None else etapas
    if isinstance(nomes, str):
        nomes = nomes.split(",")
    if not isinstance(nomes, (tuple, list)):
        raise ValueError("Use uma lista ordenada de etapas")
    reg = carregar_todos()
    if not nomes or len(nomes) > len(reg):
        raise ValueError("Quantidade inválida de etapas")
    ordem = []
    for original in nomes:
        if not isinstance(original, str):
            raise ValueError("Cada etapa precisa ser um nome")
        nome = original.strip()
        nome = ALIAS.get(nome, nome)
        if nome not in reg or nome in ordem:
            raise ValueError("Etapa desconhecida ou repetida. Opções: " + ", ".join(sorted(reg)))
        ordem.append(nome)
    if "cego" in ordem and "regeneracao" in ordem:
        raise ValueError("Escolha cego ou regeneracao")
    # Geometria sempre primeiro (a qualidade passa a ser medida sobre ela) e metadados por último.
    inicio = ["dessincronizar"] if "dessincronizar" in ordem else []
    ordem = inicio + [x for x in ordem if x not in ("metadados", "dessincronizar")] + ["metadados"]
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("Os parâmetros devem formar um dicionário de plugins")
    if set(params) - reg.keys() - ALIAS.keys():
        raise ValueError("Parâmetros destinados a plugin desconhecido")
    normalizados = {ALIAS.get(n, n): valor for n, valor in params.items()}
    if len(normalizados) != len(params):
        raise ValueError("Parâmetros repetidos para um mesmo plugin")
    params = normalizados
    for n, opcoes in params.items():
        if not isinstance(opcoes, dict) or not all(isinstance(k, str) for k in opcoes):
            raise ValueError("Opções de plugin devem formar um dicionário")
        if n not in ordem:
            raise ValueError(f"Parâmetros para uma etapa fora do plano: {n}")
    return [reg[n](**params.get(n, {})) for n in ordem]


def executar(
    img: Image.Image, etapas=None, params=None, *, dados_originais: bytes | None = None
) -> Saida:
    """Aplica o plano e valida o PNG. Com os bytes do arquivo enviado em
    dados_originais, o relatório inclui a proveniência lida do original."""
    plano = planejar(etapas, params)
    validar(img)
    antes = detectores.metadados(img)
    descartadas = secundarias(img)
    bits = bits_originais(img)
    referencia = normalizar(img)
    atual = referencia
    rel = {
        "antes": antes,
        "etapas": [],
        "referencia": {
            "modo": referencia.mode,
            "tamanho": list(referencia.size),
            "perfil_convertido": bool(img.info.get("icc_profile")),
        },
    }
    if descartadas:
        # MPO e HEIF: só a imagem principal segue. Prévias e mapas de ganho (que
        # podem guardar a foto antes da edição) não chegam à saída.
        rel["referencia"]["imagens_secundarias_descartadas"] = descartadas
    if bits > 8:
        rel["referencia"]["bits_originais"] = bits
    if dados_originais is not None:
        # Lido do arquivo como chegou: o objeto PIL já não carrega C2PA nem todos os blocos.
        rel["proveniencia_original"] = detectores.proveniencia(dados_originais)
    verificado = None
    preenchidos = 0
    for plugin in plano:
        nome = plugin.nome
        if atual.mode == "I;16" and nome != "metadados":
            raise ValueError("Para 16 bits use somente metadados")
        if faltam := plugin.faltantes():
            raise ImportError("Dependências ausentes: " + ", ".join(faltam))
        alfa = atual.getchannel("A") if nome != "metadados" and "A" in atual.getbands() else None
        resultado = plugin.aplicar(atual)
        if nome == "cego":
            verificado = resultado.relatorio
        if nome == "dessincronizar" and resultado.relatorio.get("aplicada"):
            # O desalinhamento é intencional e imperceptível. SSIM e LPIPS medem
            # o conteúdo contra a referência já alinhada à nova geometria.
            referencia = resultado.imagem
            rel["referencia"]["geometria_alterada"] = True
            # A troca de referência não pode esconder cantos preenchidos pela
            # transformação: eles reprovam a qualidade mesmo com SSIM 1,0.
            preenchidos = resultado.relatorio.get("pixels_preenchidos", 0)
            rel["referencia"]["pixels_preenchidos"] = preenchidos
        if alfa is not None and "A" not in resultado.imagem.getbands():
            resultado.imagem.putalpha(alfa)
        atual = resultado.imagem
        rel["etapas"].append({"plugin": nome, "versao": plugin.versao, **resultado.relatorio})

    rel["depois"] = detectores.metadados(atual)
    rel["qualidade"] = detectores.qualidade(referencia, atual)
    buf = io.BytesIO()
    atual.save(buf, "PNG")
    png = buf.getvalue()
    rel["arquivo_final"] = detectores.verificar_arquivo(png)
    if not rel["arquivo_final"]["limpo"]:
        raise FalhaVerificacao("A estrutura da saída PNG não foi aprovada")
    q = rel["qualidade"]
    q["meta_ssim"] = META_SSIM
    q["atingiu_meta"] = None if q["ssim"] is None else q["ssim"] > META_SSIM
    if preenchidos:
        q["atingiu_meta"] = False
    rel["estado"] = "qualidade_abaixo_meta" if q["atingiu_meta"] is False else "ok"
    rel["trustmark_final"] = {"estado": "nao_executado", "motivo": "nao_solicitado"}
    rel["dwt_final"] = {"estado": "nao_executado", "motivo": "nao_solicitado"}
    if verificado is not None:
        p = verificado["parametros"]
        with Image.open(io.BytesIO(png), formats=["PNG"]) as final:
            # Leituras apenas sobre a saída já definida e serializada.
            q.update(
                rede_lpips=REDE,
                lpips=lpips(referencia, final),
                meta_ssim=p["ssim_minimo"],
                meta_lpips=p["lpips_maximo"],
            )
            medicao = detectores.medir_trustmark(final)
            dwt = detectores.medir_dwt(final)
        q["atingiu_meta"] = not preenchidos and atende_metas(
            q["ssim"], q["lpips"], q["meta_ssim"], q["meta_lpips"]
        )
        rel["trustmark_final"] = medicao
        rel["dwt_final"] = dwt
        rel["remocao_confirmada"] = None
        if detectores.inconclusivo(medicao, dwt):
            rel["estado"] = "inconclusivo"
        elif "detectado" in {medicao["estado"], dwt["estado"]}:
            rel["estado"] = "sinal_detectado"
        elif q["pixels_identicos"]:
            rel["estado"] = "sem_alteracao"
        elif not q["atingiu_meta"]:
            rel["estado"] = "qualidade_abaixo_meta"
        else:
            rel["estado"] = "processado_sem_confirmacao"
    return Saida(atual, rel, png)


def processar(img: Image.Image, etapas=None, params=None, *, dados_originais=None):
    """Interface original que devolve a imagem e o relatório."""
    saida = executar(img, etapas, params, dados_originais=dados_originais)
    return saida.imagem, saida.relatorio
