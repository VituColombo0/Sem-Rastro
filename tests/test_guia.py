"""A referência auxiliar vem da própria entrada, sem acesso aos leitores."""

from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from semrastro import detectores
from semrastro.composicao import propostas
from semrastro.pipeline import COMPLETO, executar
from semrastro.plugins import Resultado
from semrastro.plugins.garantido import Cego
from semrastro.plugins.regeneracao import Regeneracao


def cena(lado=96):
    rng = np.random.default_rng(970)
    foto = Image.fromarray(rng.integers(20, 235, (73, lado, 3), dtype=np.uint8))
    difusao = foto.point(lambda a: 18 + a * 0.85)
    guia = foto.point(lambda a: 14 + a * 0.89)
    return foto, difusao, guia


def test_guia_somente_no_modo_completo():
    assert not Regeneracao().com_guia
    assert Cego().regenerador.com_guia
    assert Resultado(Image.new("RGB", (5, 5))).guia is None


@pytest.mark.parametrize("largura", [97, 1100])
def test_guia_deterministico_e_preserva_dimensoes(largura):
    foto, difusao, guia = cena(largura)
    a, perfil = next(propostas(foto, difusao, guia))
    b, _ = next(propostas(foto, difusao, guia))
    c, _ = next(propostas(foto, difusao, foto))
    assert a.size == foto.size and a.mode == "RGB"
    assert a.tobytes() == b.tobytes() != c.tobytes()
    assert perfil["metodo"] == "multiescala_vae"
    assert max(perfil["tamanho_trabalho"]) <= 1024


@pytest.mark.parametrize("guia", [Image.new("L", (96, 73)), Image.new("RGB", (97, 73))])
def test_guia_invalido(guia):
    foto, difusao, _ = cena()
    with pytest.raises(ValueError, match="guia"):
        next(propostas(foto, difusao, guia))


def test_guia_sem_retroalimentacao(completo_simulado):
    foto, difusao, guia = cena()
    foto.putalpha(127)
    resultados = []
    for leitura in ["detectado", "nao_detectado"]:
        with (
            patch.object(
                Regeneracao, "aplicar", return_value=Resultado(difusao, guia=guia)
            ) as gerar,
            patch.object(detectores, "medir_trustmark", return_value={"estado": leitura}) as tm,
            patch.object(detectores, "medir_dwt", return_value={"estado": leitura}) as dwt,
            patch("semrastro.plugins.garantido.lpips", side_effect=[0.1, 0.07]),
        ):
            resultado = executar(foto, COMPLETO)
        etapa = resultado.relatorio["etapas"][0]
        assert etapa["guia_vae"]
        assert etapa["indice_selecionado"] == 1
        assert resultado.imagem.getchannel("A").getextrema() == (127, 127)
        assert gerar.call_count == tm.call_count == dwt.call_count == 1
        resultados.append(resultado)
    assert resultados[0].png == resultados[1].png
    assert resultados[0].relatorio["estado"] == "sinal_detectado"
    assert resultados[1].relatorio["estado"] == "processado_sem_confirmacao"


@pytest.mark.parametrize("sinal", [-1, 1])
def test_perfil_forte_modera_detalhe_nas_bordas(sinal):
    foto = Image.new("RGB", (65, 65), (128,) * 3)
    difusao = foto.copy()
    # Evita o atalho de deslocamento uniforme, longe do ponto de medição.
    difusao.putpixel((0, 0), (129,) * 3)
    guia = foto.copy()
    guia.putpixel((32, 32), (128 + sinal * 120,) * 3)
    valores = []
    for imagem, _ in propostas(foto, difusao, guia):
        r, g, b = imagem.getpixel((32, 32))
        assert r == g == b
        valores.append((r - 128) * sinal)
    # A mesma borda de 120 níveis sofria um desvio de 86 na versão anterior.
    assert 0 < valores[0] <= 81
    assert valores == sorted(valores, reverse=True)
    assert valores[-1] > 0


@pytest.mark.parametrize("contraste,ganho", [(8, 1.0), (20, 0.925), (48, 0.85)])
def test_contraste_regula_tons_apenas_no_primeiro_perfil(contraste, ganho):
    foto = Image.new("RGB", (64, 64), (128 - contraste,) * 3)
    foto.paste((128 + contraste,) * 3, (32, 0, 64, 64))
    difusao = foto.copy()
    difusao.putpixel((32, 32), (0, 0, 0))
    opcoes = propostas(foto, difusao, foto)
    _, primeiro = next(opcoes)
    _, segundo = next(opcoes)
    assert primeiro["contraste_luma"] == pytest.approx(contraste)
    assert primeiro["ganho_tons"] == pytest.approx(ganho)
    assert segundo["ganho_tons"] == 1.0
