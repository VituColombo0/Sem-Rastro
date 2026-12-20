"""Contratos de plugins, persistência do sinal e medições opcionais."""

import json
import sys
from unittest.mock import patch

import pytest
from PIL import Image

from semrastro import cli
from semrastro import detectores as D
from semrastro.pipeline import COMPLETO, executar, planejar
from semrastro.plugins import Resultado, carregar_todos, registrar
from semrastro.plugins.garantido import Verificado
from semrastro.plugins.regeneracao import Regeneracao
from semrastro.plugins.ruido_camera import RuidoCamera


def test_parametros_separados_e_nomes_unicos():
    Verificado().params.clear()
    assert Verificado().params["lpips_maximo"] == 0.1
    with pytest.raises(ValueError, match="duplicado"):
        registrar(RuidoCamera)
    assert carregar_todos()["ruido_camera"] is RuidoCamera
    assert [p.nome for p in planejar("metadados, garantido")] == list(COMPLETO)


@pytest.mark.parametrize(
    "opcoes",
    [{"forca": 0}, {"forca": float("nan")}, {"passos": True}, {"passos": 500}, {"outro": 1}],
)
def test_parametros_invalidos(opcoes):
    with pytest.raises(ValueError):
        Regeneracao(**opcoes)


def test_dimensoes_antes_do_modelo():
    with pytest.raises(ValueError, match="estreita"):
        Regeneracao().aplicar(Image.new("RGB", (8, 4096)))


def test_ausencia_tambem_regenera(completo_simulado):
    with (
        patch.object(D, "trustmark", return_value={"trustmark": False}),
        patch.object(
            Regeneracao, "aplicar", return_value=Resultado(Image.new("RGB", (64, 64), (1, 1, 1)))
        ) as aplicar,
    ):
        out = executar(Image.new("RGB", (64, 64)), COMPLETO)
        aplicar.assert_called_once()
    assert not out.relatorio["qualidade"]["pixels_identicos"]
    assert out.relatorio["estado"] == "processado_sem_confirmacao"
    assert out.relatorio["remocao_confirmada"] is None


def test_sinal_persistente_e_qualidade_ruim_ficam_visiveis(
    monkeypatch, tmp_path, completo_simulado
):
    entrada = tmp_path / "foto.png"
    Image.new("RGB", (64, 64), "white").save(entrada)
    destino = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["semrastro", str(entrada), str(destino), "--completo"])
    with (
        patch.object(D, "trustmark", return_value={"trustmark": True}),
        patch("semrastro.pipeline.lpips", return_value=0.3),
        patch("semrastro.plugins.garantido.lpips", return_value=0.3),
        patch.object(
            Regeneracao, "aplicar", return_value=Resultado(Image.new("RGB", (64, 64), "black"))
        ),
    ):
        assert cli.main() == 3
    rel = json.loads((destino / "relatorio.json").read_text())["foto.png"]
    assert rel["estado"] == "sinal_detectado"
    assert not rel["qualidade"]["pixels_identicos"]
    assert not rel["qualidade"]["atingiu_meta"]


@pytest.mark.parametrize("falha", [ImportError, RuntimeError])
def test_falha_de_detector_inconclusiva(falha, completo_simulado):
    with patch.object(D, "trustmark", side_effect=falha):
        out = executar(Image.new("RGB", (64, 64)), COMPLETO)
    assert out.relatorio["estado"] == "inconclusivo"


def test_verifica_os_bytes_finais(completo_simulado):
    with patch.object(D, "trustmark", return_value={"trustmark": True}) as marca:
        out = executar(Image.new("RGB", (64, 64)), ["verificado", "ruido_camera"])
    marca.assert_called_once()
    assert marca.call_args.args[0].format == "PNG"
    assert out.relatorio["estado"] == "sinal_detectado"


def test_qualidade_baixa_sinalizada():
    with patch.object(
        RuidoCamera, "aplicar", return_value=Resultado(Image.new("RGB", (64, 64), "black"))
    ):
        out = executar(Image.new("RGB", (64, 64), "white"), "ruido_camera")
    assert out.relatorio["estado"] == "qualidade_abaixo_meta"


def test_detector_sem_resposta():
    with patch.object(D, "trustmark", return_value={"trustmark": None}):
        assert D.medir_trustmark(Image.new("RGB", (32, 32)))["estado"] == "erro"
