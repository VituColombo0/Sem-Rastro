import json
import sys

import numpy as np
import pytest
from PIL import Image

from bateria.prova import carga, consolidar, correspondencia, preparar
from semrastro import cli
from semrastro.pipeline import executar, parametros_modelo, planejar
from semrastro.plugins.regeneracao import Regeneracao


def test_cargas_reproduziveis_e_distintas():
    for grupo, bits in [("rivagan", 32), ("dwt_novo", 96), ("stable_signature", 48)]:
        primeira = carga("ensaio", grupo, "imagem")
        assert primeira.size == bits
        assert np.array_equal(primeira, carga("ensaio", grupo, "imagem"))
        if grupo != "stable_signature":
            assert not np.array_equal(primeira, carga("ensaio", grupo, "outra"))


def test_marca_invalida_nao_e_negativa():
    with pytest.raises(ValueError):
        correspondencia(np.zeros(48), np.zeros(32))
    assert correspondencia(np.zeros(20), np.array([0] * 17 + [1] * 3))["positivo"]


def test_excluir_negativos_iniciais_e_falsos_positivos():
    def simular(antes, controle):
        return {
            "antes": {"positivo": antes},
            "depois": {"positivo": False},
            "controle": {"positivo": controle},
            "valida": antes and not controle,
            "atingiu_criterio": antes and not controle,
            "relatorio": {"qualidade": {"ssim": 0.91, "lpips": 0.065, "atingiu_meta": True}},
            "lpips_fonte": 0.06,
        }

    r = consolidar([simular(True, False), simular(False, False), simular(True, True)])
    assert r["validas"] == r["atingiram_criterio"] == 1
    assert r["falsos_positivos_controle"] == 1


def test_rejeita_vazamento(tmp_path):
    for n in ["dev", "prova"]:
        (tmp_path / n).mkdir()
        Image.new("RGB", (80, 70)).save(tmp_path / n / (n + ".png"))
    with pytest.raises(ValueError, match="desenvolvimento"):
        preparar(tmp_path / "prova", tmp_path / "dev")


def test_catalogo(monkeypatch):
    monkeypatch.setenv("SEMRASTRO_MODELOS", json.dumps({"org/alternativo": "a" * 40}))
    cfg = parametros_modelo("verificado", "org/alternativo")
    assert planejar("cego", cfg)[0].regenerador.revisao == "a" * 40
    with pytest.raises(ValueError):
        Regeneracao(modelo="desconhecido")
    with pytest.raises(ValueError):
        parametros_modelo("metadados", "org/alternativo")


def test_padrao_tem_ruido_e_metadados():
    img = Image.new("RGB", (40, 40), "white")
    assert [p.nome for p in planejar()] == ["ruido_camera", "metadados"]
    assert executar(img).png == executar(img, "ruido_camera,metadados").png


def test_novo_lote_nao_sobrescreve(tmp_path, monkeypatch):
    foto = tmp_path / "foto.png"
    Image.new("RGB", (40, 40), "red").save(foto)
    destino = tmp_path / "saida"
    monkeypatch.setattr(sys, "argv", ["semrastro", str(foto), str(destino), "--novo-lote"])
    assert cli.main() == cli.main() == 0
    assert len(list(destino.glob("*/foto.png"))) == 2
