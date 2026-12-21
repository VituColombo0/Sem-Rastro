"""A avaliação nunca troca o arquivo marcado nem descarta uma reprovação."""

from hashlib import sha256
from unittest.mock import Mock

import pytest
from PIL import Image

from bateria import pareada, prova, rodar
from semrastro import detectores
from semrastro.arquivos import publicar_json
from semrastro.experimentos import referencia


def _protocolo(info):
    return dict(
        familias=["rivagan"],
        fontes=[info],
        lado=512,
        semente="exemplo",
        ssim_exclusivo=0.85,
        lpips_exclusivo=0.1,
        limiar_bits_inclusivo=0.85,
        rejeitar_mensagem_invertida=True,
        pesos_stable_signature=prova.ARQUIVOS,
    )


@pytest.mark.parametrize(
    "campo,valor",
    [
        ("familias", ["rivagan", "rivagan"]),
        ("familias", ["../fora"]),
        ("fontes", []),
        ("ssim_exclusivo", 0.849),
        ("lpips_exclusivo", 0.11),
        ("rejeitar_mensagem_invertida", False),
        ("limiar_bits_inclusivo", 0.90),
        ("lado", 256),
        ("semente", ""),
        ("pesos_stable_signature", {}),
    ],
)
def test_protocolo_nao_aceita_alteracoes(campo, valor):
    p = _protocolo({"arquivo": "a", "sha256": "h", "sha256_rgb512": "i"})
    p[campo] = valor
    with pytest.raises(ValueError):
        pareada._protocolo(p)


def test_carrega_par_com_controle_e_recusa_png_alterado(tmp_path):
    f = tmp_path / "fontes" / "fonte.png"
    f.parent.mkdir()
    imagem = Image.new("RGB", (512, 512))
    imagem.save(f)
    info = {**referencia(f), "sha256_rgb512": sha256(imagem.tobytes()).hexdigest()}
    dest = tmp_path / "prova"
    pasta = dest / "rivagan" / info["sha256"]
    pasta.mkdir(parents=True)
    imagem.save(pasta / "entrada.png")
    linha = dict(
        **info,
        entrada_sha256=info["sha256"],
        valida=True,
        atingiu_criterio=False,
        antes={"positivo": True},
        controle={"positivo": False},
        depois={"positivo": False, "invertida": True},
        relatorio={"qualidade": {"ssim": 0.92, "lpips": 0.04}},
        lpips_fonte=0.08,
    )
    grupo = prova.consolidar([linha])
    assert grupo["negativas_depois_entre_validas"] == 0 and grupo["inversoes_entre_validas"] == 1
    publicar_json(dest / "protocolo.json", _protocolo(info))
    publicar_json(dest / "resumo.json", dict(grupos={"rivagan": grupo}, erros=[], codigo_saida=3))
    publicar_json(dest / "rivagan.json", [linha])
    publicar_json(pasta / "resultado.json", linha)
    _, casos = pareada.carregar(dest, f.parent)
    assert len(casos) == 1 and casos[0].entrada().tobytes() == imagem.tobytes()
    (pasta / "entrada.png").write_bytes(b"outra")
    with pytest.raises(ValueError, match="alterado"):
        casos[0].entrada()
    f.write_bytes(b"alterada")
    with pytest.raises(ValueError, match="Fonte"):
        pareada.carregar(dest, f.parent)


def test_validade_exige_controle_negativo_e_mensagem_correta():
    assert not prova.entrada_valida({"positivo": True}, {"positivo": False, "invertida": True})
    assert not prova.entrada_valida(
        {"positivo": True, "mensagem_confere": False}, {"positivo": False}
    )


def test_conjunta_requer_mesmo_par():
    def par(cpu, cuda, valida=True):
        return dict(
            familia="rivagan", valida=valida, cpu=dict(aprovada=cpu), cuda=dict(aprovada=cuda)
        )

    res = pareada.resumo_pares(
        [par(True, False), par(False, True), par(True, True, False)], ["rivagan"]
    )
    assert res["codigo_saida"] == 3
    assert res["grupos"]["rivagan"] == dict(
        validas=2, processadas=3, cpu=1, cuda=1, atingiram_criterio=0
    )
    assert pareada.resumo_pares([par(True, True)], ["rivagan", "trustmark"])["codigo_saida"] == 1


def test_resumo_de_desenvolvimento_distingue_lpips_ausente():
    def linha(d=None, inv=False):
        return dict(
            antes=dict(marca_presente=True, trustmark=True),
            depois=dict(marca_presente=False, invertida=inv, trustmark=False),
            segundos=1,
            relatorio=dict(
                estado="ok", arquivo_final=dict(limpo=True), qualidade=dict(ssim=0.90, lpips=d)
            ),
        )

    r = rodar.consolidar([linha(), linha(0.03), linha(0.1), linha(0.04, True)])
    assert r["ambas_removidas_ssim_acima_085"] == 3 and r["ambas_removidas_ssim_e_lpips"] == 1
    assert r["dwt"]["positivos_finais"] == 1


@pytest.mark.parametrize(
    "sinal,distancia,esperado", [(True, 0.05, False), (False, 0.1, False), (False, 0.05, True)]
)
def test_releitura_e_distancia_cruzada_influem_no_veredito(monkeypatch, sinal, distancia, esperado):
    entrada = Image.new("RGB", (16, 16))
    saida = Image.new("RGB", (16, 16), (1, 1, 1))
    medida = {
        "saida_sha256": "saida",
        "segundos": 1,
        "relatorio": dict(
            etapas=[
                dict(
                    plugin="cego",
                    versao=pareada.Cego.versao,
                    parametros=pareada.Cego.parametros,
                    perfil={},
                ),
                dict(plugin="metadados"),
            ],
            qualidade=dict(
                ssim=0.92,
                lpips=0.05,
                rede_lpips=pareada.REDE,
                atingiu_meta=True,
                pixels_identicos=False,
            ),
            arquivo_final=dict(limpo=True),
            estado="processado_sem_confirmacao",
            trustmark_final=dict(leituras={"cuda": False, "cpu": False}, estado="nao_detectado"),
            dwt_final=dict(estado="nao_detectado"),
        ),
    }
    monkeypatch.setattr(detectores, "qualidade", lambda *_: {"ssim": 0.92})
    monkeypatch.setattr(
        detectores, "medir_dwt", lambda _: dict(estado="nao_detectado", bits_ok_pct=45)
    )
    monkeypatch.setattr(pareada, "lpips", lambda *_: 0.05)
    monkeypatch.setattr(
        pareada, "_reler", lambda _: {"cpu1": [False, sinal, False], "cuda": [False] * 3}
    )
    ensaio = Mock()
    ensaio.conferir.return_value = {"positivo": False}
    item = pareada._conferir(entrada, saida, medida, distancia, "cuda", ensaio, None)
    assert item["aprovada"] is esperado
    assert item["trustmark_cpu"] is sinal
    ensaio.conferir.assert_called_once()
