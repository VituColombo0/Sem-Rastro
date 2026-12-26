"""Transformação cega. O plugin não recebe identificadores ou leituras de marcas."""

from dataclasses import asdict
from typing import ClassVar

from ..ajuste import aplicar_ajuste, escolher
from ..composicao import composicoes, transicao_detalhe
from ..detectores import qualidade
from ..percepcao import META_LPIPS, META_SSIM, atende_metas, lpips
from . import Plugin, Resultado, registrar
from .regeneracao import Regeneracao


def _melhora(anterior, nova):
    return (
        nova["atingiu_meta"]
        and nova["ssim"] > anterior["ssim"]
        and nova["lpips"] < anterior["lpips"]
    )


def _rampa(t):
    return min(1.0, max(0.0, t))


def _textura_densa(perfil):
    return _rampa((perfil.get("textura_luma", 0.0) - 12) / 4)


def _atenuacao_luma(perfil, ssim):
    """Preserve textura na transição entre os dois ganhos de detalhe."""
    if perfil["metodo"] != "multiescala_vae" or perfil["limite_cor"] != 22:
        return 0.0
    t = transicao_detalhe(perfil["contraste_luma"])
    # A proteção chega a 15% no centro e se anula nos dois extremos.
    # Ela só participa do refinamento existente, antes do arredondamento.
    mistura = 4 * t * (1 - t)
    return 0.15 * (mistura * _textura_densa(perfil) * _rampa((0.90 - ssim) / 0.01))


def _atenuacao(perfil, ssim, distancia):
    """Reserva até 1,8% do resíduo para um único refinamento de qualidade."""
    if perfil["metodo"] != "multiescala_vae" or perfil["limite_cor"] < 14:
        return 0.0

    # Nos perfis de menor intensidade o detalhe já foi reduzido. No mais
    # forte, module também a parcela inicial pela similaridade estrutural.
    forte = perfil["limite_cor"] == 22
    inicial = _rampa((ssim - 0.885) / 0.005) if forte else 1.0
    adicional = _rampa((ssim - 0.90) / 0.01)
    desvio = _rampa((distancia - 0.035) / 0.005)
    # Em áreas lisas, o perfil com reforço de cor já redistribui o detalhe.
    # No perfil regular, suavize o início e antecipe a segunda parcela
    # gradualmente, conforme aumenta a distância perceptual.
    if forte and perfil.get("ganho_cor", 1.0) == 1.0:
        inicial **= 1.5
        antecipada = _rampa((ssim - 0.895) / 0.005) ** 2
        adicional = (1 - desvio) * adicional + desvio * antecipada
    # Reduza o refinamento gradualmente nos últimos 0,005 de LPIPS antes
    # do corte. Uma diferença pequena na medida não deve desligá-lo de uma vez.
    perceptual = (0.004 * inicial + 0.014 * adicional) * _rampa((0.06 - distancia) / 0.005)

    # Perto do piso de SSIM, tente recuperar margem mesmo com LPIPS mais
    # alto. Use a maior das duas reduções para não somar seus efeitos.
    faixa = META_SSIM + 0.005
    estrutural = 0.016 * _rampa((faixa - ssim) / (faixa - META_SSIM))
    # Evite somar a correção inteira à proteção de bordas de alto contraste.
    contraste = perfil["contraste_luma"]
    margem = _rampa((72 - contraste) / 12)
    base = margem * max(perceptual, estrutural)
    # Em áreas lisas já há um perfil de cor próprio. Ative a margem
    # complementar de forma contínua entre seis e sete níveis de textura.
    reserva = 0.012 * _rampa(perfil.get("textura_luma", 0.0) - 6)
    if not forte:
        # Nos perfis intermediários, o detalhe já é menor. Reserve margem
        # estrutural nas regiões de textura moderada antes de chegar ao piso.
        perto = _rampa((META_SSIM + 0.015 - ssim) / 0.005)
        peso = _rampa((distancia - 0.04) / 0.01) * margem * (1 - _textura_densa(perfil))
        return max(base, reserva * perto * peso)

    # No perfil mais forte, bordas e texturas densas podem justificar um
    # recuo mesmo quando a margem original é zero. Use o maior dos sinais
    # de luminância, em níveis de 8 bits, sem acumular duas correções.
    textura = _textura_densa(perfil)
    bordas = _rampa((contraste - 96) / 16)
    # Preserve a proteção estrutural junto ao piso e evite mexer em cenas
    # que já têm distância perceptual pequena.
    folga = _rampa((ssim - faixa) / 0.005)
    peso = max(textura, bordas) * desvio * folga
    ajustada = base * (1 - peso) + 0.016 * peso
    # Perto do teto de LPIPS, tente reduzir o desvio mesmo em áreas lisas.
    # Preserve a proteção junto ao piso de SSIM e não acumule atenuações.
    protecao = 0.012 * _rampa((distancia - 0.08) / 0.01) * folga
    # Em cenas de baixo contraste, pequenas variações de cor podem ter
    # peso perceptual alto mesmo com SSIM confortável.
    baixo_contraste = _rampa((36 - contraste) / 8)
    cor = reserva * baixo_contraste * _rampa((distancia - 0.05) / 0.01)
    return max(ajustada, protecao, cor)


@registrar
class Cego(Plugin):
    nome = "cego"
    versao = "0.3.12"
    requer = (*Regeneracao.requer, "torchvision", "torchmetrics")
    parametros: ClassVar[dict] = {
        "modelo": Regeneracao.parametros["modelo"],
        "forca": 0.12,
        "semente": None,  # sorteada e não registrada; inteiro para repetir
        "ssim_minimo": META_SSIM,
        "lpips_maximo": META_LPIPS,
    }
    limites: ClassVar[dict] = {"ssim_minimo": (0, 1), "lpips_maximo": (0, 1)}

    def __init__(self, **params):
        super().__init__(**params)
        self.regenerador = Regeneracao(
            **{k: self.params[k] for k in ("modelo", "forca", "semente")}
        )

        self.regenerador.com_guia = True

    def aplicar(self, img):
        # Uma difusão e um guia opcional do mesmo VAE, sem leitura de marcas.
        rgb = img.convert("RGB")
        etapa = self.regenerador.aplicar(rgb)
        reconstruida = etapa.imagem.convert("RGB")
        tentativas = []
        selecionada = None
        alfa = img.getchannel("A") if "A" in img.getbands() else None

        def avaliar(proposta, perfil):
            if alfa is not None:
                proposta.putalpha(alfa)
            q = qualidade(img, proposta)
            distancia = lpips(img, proposta)
            aprovada = not q["pixels_identicos"] and atende_metas(
                q["ssim"], distancia, self.params["ssim_minimo"], self.params["lpips_maximo"]
            )
            tentativas.append(
                {
                    **perfil,
                    "ssim": q["ssim"],
                    "lpips": distancia,
                    "atingiu_meta": aprovada,
                    "pixels_identicos": q["pixels_identicos"],
                }
            )
            return tentativas[-1]

        for compor, perfil in composicoes(rgb, reconstruida, etapa.guia):
            proposta = compor()
            base = avaliar(proposta, perfil)
            if selecionada is None or not base["pixels_identicos"]:
                selecionada = proposta, perfil, len(tentativas) - 1
            if base["pixels_identicos"]:
                break
            if not base["atingiu_meta"]:
                continue

            # O primeiro perfil aprovado fica disponível até o fim. Só o
            # substitua se as duas métricas melhorarem após a quantização.
            fator = _atenuacao(perfil, base["ssim"], base["lpips"])
            if fator:
                luma = _atenuacao_luma(perfil, base["ssim"])
                ajuste = compor(fator, atenuacao_luma=luma)
                novo = {**perfil, "atenuacao": fator}
                if luma:
                    novo["atenuacao_luma"] = luma
                medicao = avaliar(ajuste, novo)
                if _melhora(base, medicao):
                    selecionada = ajuste, novo, len(tentativas) - 1
            break
        imagem, perfil, indice = selecionada
        anterior = tentativas[indice]
        # O ajuste opera na escala nativa do guia. Fora desta faixa a
        # difusão e a composição originais continuam disponíveis.
        if (
            anterior["atingiu_meta"]
            and perfil["metodo"] == "multiescala_vae"
            and min(rgb.size) >= 256
            and max(rgb.size) <= 1024
        ):
            plano = escolher(perfil, anterior["ssim"], anterior["lpips"])
            # A correção de cor suavizada é reservada às texturas leves.
            if plano is not None and (not plano.sigma_cor or perfil["textura_luma"] <= 10):
                proposta = aplicar_ajuste(rgb, imagem, plano)
                novo = {**perfil, "ajuste_final": asdict(plano), "indice_base": indice}
                if _melhora(anterior, avaliar(proposta, novo)):
                    imagem, perfil, indice = proposta, novo, len(tentativas) - 1
        return Resultado(
            imagem,
            {
                "regeneracao": etapa.relatorio,
                "guia_vae": etapa.guia is not None,
                "tentativas": tentativas,
                "indice_selecionado": indice,
                "perfil": perfil,
                "peso": perfil.get("peso"),
                "parametros": self.params,
            },
        )


Verificado = Garantido = Cego
