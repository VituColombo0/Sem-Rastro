"""Contratos da correção final de luminância e cor do modo cego."""

from unittest.mock import Mock, patch

import numpy as np
import pytest
from PIL import Image

from semrastro import detectores
from semrastro.ajuste import Ajuste, aplicar_ajuste
from semrastro.pipeline import COMPLETO, executar
from semrastro.plugins import Resultado, garantido
from semrastro.plugins.regeneracao import Regeneracao


def cena(tamanho=(256, 256)):
    dados = np.random.default_rng(43).integers(20, 230, (*tamanho, 3), dtype=np.uint8)
    x = Image.fromarray(dados)
    y = Image.fromarray(dados + np.array([19, 9, 7], dtype=np.uint8))
    return x, y


@pytest.mark.parametrize(
    "plano",
    [
        Ajuste(luma=-8),
        Ajuste(cor=-10),
        Ajuste(luma=-4, cor=-4),
        Ajuste(luma=-20, cor=10, sigma_luma=1),
        Ajuste(luma=-25, cor=25, sigma_cor=2),
    ],
)
def test_determinismo_saturacao_e_imutabilidade(plano):
    x, y = cena((53, 81))
    y.putpixel((1, 1), (255, 0, 255))
    x.putpixel((1, 1), (0, 255, 0))
    antes = x.tobytes(), y.tobytes()
    a = aplicar_ajuste(x, y, plano)
    b = aplicar_ajuste(x, y, plano)
    assert a.size == x.size and a.mode == "RGB"
    assert a.tobytes() == b.tobytes()
    assert a.getpixel((1, 1))[0] > 128 and a.getpixel((1, 1))[1] < 128
    assert (x.tobytes(), y.tobytes()) == antes


def test_separacao_das_bandas():
    x = Image.new("RGB", (21, 21), (100,) * 3)
    y = Image.new("RGB", (21, 21), (150,) * 3)
    assert aplicar_ajuste(x, y, Ajuste(cor=-20)).tobytes() == y.tobytes()
    assert aplicar_ajuste(x, y, Ajuste(luma=-10)).getpixel((0, 0)) == (145,) * 3
    assert aplicar_ajuste(x, y, Ajuste(luma=-20, sigma_luma=1)).tobytes() == y.tobytes()


def configurar(monkeypatch, x, y, plano):
    guia = Resultado(y, guia=x)
    gerar = Mock(return_value=guia)
    monkeypatch.setattr(Regeneracao, "aplicar", gerar)
    perfil = dict(metodo="multiescala_vae", contraste_luma=45, textura_luma=8, limite_cor=18)
    monkeypatch.setattr(garantido, "composicoes", lambda *_: [(lambda *_a, **_k: y.copy(), perfil)])
    monkeypatch.setattr(garantido, "_atenuacao", lambda *_: 0.0)
    monkeypatch.setattr(garantido, "escolher", lambda *_: plano)
    return gerar


@pytest.mark.parametrize(
    "ssim,lpips,igual,indice",
    [
        (0.94, 0.04, False, 1),
        (0.93, 0.04, False, 0),
        (0.94, 0.05, False, 0),
        (0.94, 0.07, False, 0),
        (0.91, 0.04, False, 0),
        (0.85, 0.04, False, 0),
        (0.98, 0.10, False, 0),
        (1.0, 0.0, True, 0),
    ],
)
def test_aceita_apenas_ganho_duplo(monkeypatch, ssim, lpips, igual, indice):
    x, y = cena()
    alfa = x.getchannel("R")
    x.putalpha(alfa)
    plano = Ajuste(luma=-10, cor=-10)
    gerar = configurar(monkeypatch, x, y, plano)
    lis = Mock(side_effect=[0.05, lpips])
    monkeypatch.setattr(garantido, "lpips", lis)
    monkeypatch.setattr(
        garantido,
        "qualidade",
        Mock(
            side_effect=[
                dict(ssim=0.93, pixels_identicos=False),
                dict(ssim=ssim, pixels_identicos=igual),
            ]
        ),
    )
    r = garantido.Cego().aplicar(x)
    gerar.assert_called_once()
    assert lis.call_count == 2
    assert r.relatorio["indice_selecionado"] == indice
    assert r.relatorio["tentativas"][-1]["indice_base"] == 0
    assert ("ajuste_final" in r.relatorio["perfil"]) == bool(indice)
    esperado = aplicar_ajuste(x, y, plano) if indice else y
    assert r.imagem.convert("RGB").tobytes() == esperado.tobytes()
    assert r.imagem.getchannel("A").tobytes() == alfa.tobytes()


def test_aplica_sobre_a_proposta_selecionada(monkeypatch):
    x, y = cena()
    configurar(monkeypatch, x, y, Ajuste(luma=-10))
    monkeypatch.setattr(garantido, "_atenuacao", lambda *_: 0.01)
    monkeypatch.setattr(garantido, "lpips", Mock(side_effect=[0.05, 0.04, 0.03]))
    monkeypatch.setattr(
        garantido,
        "qualidade",
        Mock(side_effect=[dict(ssim=s, pixels_identicos=False) for s in [0.92, 0.94, 0.95]]),
    )
    r = garantido.Cego().aplicar(x)
    assert r.relatorio["indice_selecionado"] == 2
    assert r.relatorio["perfil"]["indice_base"] == 1
    assert "ajuste_final" not in r.relatorio["tentativas"][1]


@pytest.mark.parametrize(
    "tamanho,plano",
    [((255, 512), Ajuste(luma=-5)), ((256, 1025), Ajuste(luma=-5)), ((256, 256), None)],
)
def test_preserva_proposta_fora_do_perfil(monkeypatch, tamanho, plano):
    x, y = cena(tamanho)
    configurar(monkeypatch, x, y, plano)
    monkeypatch.setattr(garantido, "qualidade", lambda *_: dict(ssim=0.92, pixels_identicos=False))
    monkeypatch.setattr(garantido, "lpips", lambda *_: 0.05)
    r = garantido.Cego().aplicar(x)
    assert r.imagem.tobytes() == y.tobytes()
    assert len(r.relatorio["tentativas"]) == 1


def test_independente_das_leituras_finais(monkeypatch, completo_simulado):
    x, y = cena()
    gerar = configurar(monkeypatch, x, y, Ajuste(luma=-10, cor=-10))
    monkeypatch.setattr(garantido, "lpips", Mock(side_effect=[0.05, 0.04] * 2))
    resultados = []
    for estado in ["detectado", "nao_detectado"]:
        with (
            patch.object(detectores, "medir_trustmark", return_value={"estado": estado}) as tm,
            patch.object(detectores, "medir_dwt", return_value={"estado": estado}) as dwt,
        ):
            resultados.append(executar(x, COMPLETO))
            tm.assert_called_once()
            dwt.assert_called_once()
            assert tm.call_args.args[0].format == "PNG"
    assert gerar.call_count == 2
    assert "ajuste_final" in resultados[0].relatorio["etapas"][0]["perfil"]
    assert resultados[0].png == resultados[1].png
    assert [r.relatorio["estado"] for r in resultados] == [
        "sinal_detectado",
        "processado_sem_confirmacao",
    ]


def test_bloqueia_cor_suavizada_em_textura_densa(monkeypatch):
    x, y = cena()
    configurar(monkeypatch, x, y, Ajuste(luma=-25, cor=25, sigma_cor=2))
    perfil = dict(metodo="multiescala_vae", contraste_luma=45, textura_luma=11, limite_cor=18)
    monkeypatch.setattr(garantido, "composicoes", lambda *_: [(lambda *_a, **_k: y.copy(), perfil)])
    monkeypatch.setattr(garantido, "qualidade", lambda *_: dict(ssim=0.92, pixels_identicos=False))
    medir = Mock(return_value=0.05)
    monkeypatch.setattr(garantido, "lpips", medir)
    r = garantido.Cego().aplicar(x)
    medir.assert_called_once()
    assert r.imagem.tobytes() == y.tobytes()


@pytest.mark.parametrize(
    "textura,contraste,limite,ssim,lpips,esperado",
    [
        (7, 35, 14, 0.859, 0.06, Ajuste(luma=-25, cor=25, sigma_cor=2)),
        (7, 35, 18, 0.86, 0.06, None),
        (8, 40, 14, 0.86, 0.09, Ajuste(cor=-4)),
        (5, 40, 22, 0.86, 0.05, Ajuste(luma=-25, cor=25, sigma_cor=4)),
        (9, 55, 22, 0.87, 0.04, None),
        (5, 44, 22, 0.89, 0.03, Ajuste(luma=-4, cor=-4)),
        (9, 44, 22, 0.92, 0.03, Ajuste(luma=-3)),
        (10, 55, 22, 0.87, 0.04, Ajuste(luma=-20, cor=10, sigma_luma=1)),
        (10, 55, 22, 0.87, 0.05, None),
        (9, 55, 22, 0.89, 0.06, Ajuste(luma=-10)),
        (10, 55, 14, 0.89, 0.07, Ajuste(cor=-50, sigma_cor=4)),
        (10, 55, 22, 0.90, 0.07, None),
        (7, 45, 22, 0.86, 0.06, Ajuste(luma=-25, cor=10)),
    ],
)
def test_limites_da_calibracao(textura, contraste, limite, ssim, lpips, esperado):
    perfil = dict(textura_luma=textura, contraste_luma=contraste, limite_cor=limite)
    assert garantido.escolher(perfil, ssim, lpips) == esperado
