"""Contratos da composição cega e do avaliador de prova."""

from unittest.mock import Mock, patch

import numpy as np
import pytest
from PIL import Image

from bateria.prova import Ensaio, carga, correspondencia
from semrastro import detectores
from semrastro.composicao import propostas
from semrastro.percepcao import atende_metas
from semrastro.pipeline import COMPLETO, executar
from semrastro.plugins import Resultado
from semrastro.plugins.garantido import Cego
from semrastro.plugins.regeneracao import Regeneracao


def textura(largura=97):
    a = np.random.default_rng(403).integers(30, 218, (73, largura, 3), dtype=np.uint8)
    return Image.fromarray(a)


@pytest.mark.parametrize("largura", [97, 1301])
def test_composicao_preserva_formato_e_nao_modifica_entrada(largura):
    foto = textura(largura)
    anterior = foto.tobytes()
    reconstruida = foto.point(lambda x: x // 2 + 50)
    candidatos = list(propostas(foto, reconstruida))
    assert len(candidatos) > 1
    for img, perfil in candidatos:
        assert img.mode == "RGB" and img.size == foto.size
        assert perfil["metodo"] == "multiescala"
        assert max(perfil["tamanho_trabalho"]) <= 1024
    assert candidatos[0][0].tobytes() != candidatos[-1][0].tobytes()
    assert foto.tobytes() == anterior


def test_rejeita_geometrias_diferentes():
    with pytest.raises(ValueError, match="dimensões"):
        next(propostas(textura(), textura(98)))


@pytest.mark.parametrize(
    "ssim,lpips", [(None, 0.01), (1.0, None), (0.9, float("nan")), (float("inf"), 0.01)]
)
def test_fidelidade_exige_duas_medidas_finitas(ssim, lpips):
    assert not atende_metas(ssim, lpips)


def test_fronteira_e_uma_regeneracao(completo_simulado):
    img = textura()
    mudada = img.point(lambda x: x // 2 + 50)
    img.putalpha(88)
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(mudada)) as gerar,
        patch("semrastro.plugins.garantido.lpips", side_effect=[0.10, 0.09999]),
        patch.object(detectores, "medir_dwt", return_value={"estado": "nao_aplicavel"}) as dwt,
        patch.object(detectores, "medir_trustmark", return_value={"estado": "nao_detectado"}) as tm,
    ):
        out = executar(img, COMPLETO)
    gerar.assert_called_once()
    dwt.assert_called_once()
    tm.assert_called_once()
    assert out.imagem.getchannel("A").tobytes() == img.getchannel("A").tobytes()
    etapa = out.relatorio["etapas"][0]
    assert etapa["indice_selecionado"] == 1
    assert [t["atingiu_meta"] for t in etapa["tentativas"]] == [False, True]
    assert etapa["perfil"]["metodo"] == "multiescala"


def test_tentativa_identica_nao_apaga_ultima_mudanca(completo_simulado):
    foto = Image.new("RGB", (65, 67), "gray")
    with patch("semrastro.plugins.garantido.lpips", return_value=0.12):
        resultado = Cego().aplicar(foto)
    rel = resultado.relatorio
    assert not any(t["atingiu_meta"] for t in rel["tentativas"])
    assert rel["tentativas"][-1]["pixels_identicos"]
    assert not rel["tentativas"][rel["indice_selecionado"]]["pixels_identicos"]
    assert resultado.imagem.tobytes() != foto.tobytes()


def test_inversao_tambem_e_registrada():
    marca = np.zeros(20, dtype=np.uint8)
    leitura = correspondencia(marca, [1] * 17 + [0] * 3)
    assert leitura["invertida"] and not leitura["positivo"]
    assert not correspondencia(marca, [1] * 16 + [0] * 4)["invertida"]


def test_trustmark_exige_mensagem_exata_na_entrada_e_registra_outra_na_saida(monkeypatch):
    marca = carga("novo", "trustmark", "a")
    assert marca != carga("novo", "trustmark", "b")
    modelo = Mock()
    modelo.decode.side_effect = [(marca, True, 1), ("outro", True, 1), ("", None, 1)]
    monkeypatch.setattr(detectores, "modelo_trustmark", lambda: modelo)
    ensaio = Ensaio("trustmark", None)
    foto = textura()
    assert ensaio.conferir(foto, marca) == {"positivo": True, "mensagem_confere": True}
    assert ensaio.conferir(foto, marca) == {"positivo": True, "mensagem_confere": False}
    with pytest.raises(ValueError, match="inconclusiva"):
        ensaio.conferir(foto, marca)
