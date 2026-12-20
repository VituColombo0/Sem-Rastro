"""O modo completo transforma antes de qualquer leitura de marca."""

from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image

from bateria.rodar import consolidar
from semrastro import detectores as D
from semrastro.pipeline import COMPLETO, executar
from semrastro.plugins import Resultado
from semrastro.plugins.regeneracao import Regeneracao


@pytest.mark.usefixtures("completo_simulado")
def test_ordem_e_independencia():
    img = Image.new("RGBA", (256, 256), (100, 120, 140, 90))
    eventos = []

    def reconstruir(im):
        eventos.append("gerou")
        return Resultado(im.point(lambda x: x + 1))

    def medir(im):
        eventos.append(("leu", im.format))
        return {"estado": "detectado"}

    with (
        patch.object(Regeneracao, "aplicar", side_effect=reconstruir),
        patch.object(D, "medir_dwt", side_effect=medir),
        patch.object(D, "medir_trustmark", side_effect=medir),
    ):
        positiva = executar(img, COMPLETO)
    assert eventos == ["gerou", ("leu", "PNG"), ("leu", "PNG")]
    with (
        patch.object(D, "medir_dwt", return_value={"estado": "nao_detectado"}),
        patch.object(D, "medir_trustmark", return_value={"estado": "nao_detectado"}),
    ):
        negativa = executar(img, COMPLETO)
    assert positiva.png == negativa.png
    assert positiva.relatorio["estado"] == "sinal_detectado"
    assert negativa.relatorio["estado"] == "processado_sem_confirmacao"
    with Image.open(BytesIO(positiva.png)) as gravada:
        assert gravada.getpixel((0, 0)) == (101, 121, 141, 90)


def test_identidade_nunca_e_sucesso(completo_simulado):
    img = Image.new("RGB", (64, 64))
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(img)),
        patch.object(D, "trustmark", return_value={"trustmark": False}),
    ):
        out = executar(img, COMPLETO)
    assert out.relatorio["estado"] == "sem_alteracao"
    assert out.relatorio["remocao_confirmada"] is None


@pytest.mark.parametrize(
    ("ssim", "distancia", "aprovada"),
    [(0.85, 0.01, False), (0.96, 0.101, False), (0.91, 0.1, False), (0.850001, 0.099999, True)],
)
def test_limites_independentes(ssim, distancia, aprovada, completo_simulado):
    with (
        patch.object(D, "trustmark", return_value={"trustmark": False}),
        patch.object(D, "qualidade", return_value={"ssim": ssim, "pixels_identicos": False}),
        patch("semrastro.pipeline.lpips", return_value=distancia),
    ):
        saida = executar(Image.new("RGB", (64, 64)), COMPLETO)
    assert saida.relatorio["qualidade"]["atingiu_meta"] is aprovada


def test_proposta_escolhida_por_qualidade(completo_simulado):
    with (
        patch.object(D, "trustmark", return_value={"trustmark": False}),
        patch("semrastro.plugins.garantido.lpips", side_effect=[0.25, 0.09]),
        patch.object(
            Regeneracao,
            "aplicar",
            return_value=Resultado(Image.new("RGB", (64, 64), (105, 105, 105))),
        ),
    ):
        saida = executar(Image.new("RGB", (64, 64), (100, 100, 100)), COMPLETO)
    assert saida.relatorio["etapas"][0]["peso"] == 0.8


@pytest.mark.parametrize(
    "estado,esperado",
    [("erro", "inconclusivo"), ("nao_executado", "inconclusivo"), ("detectado", "sinal_detectado")],
)
def test_ultima_leitura_dwt_prevalece(estado, esperado, completo_simulado):
    with (
        patch.object(D, "trustmark", return_value={"trustmark": False}),
        patch.object(D, "medir_dwt", return_value={"estado": estado}) as leitor,
    ):
        saida = executar(Image.new("RGB", (256, 256)), COMPLETO)
    leitor.assert_called_once()
    assert leitor.call_args.args[0].format == "PNG"
    assert saida.relatorio["estado"] == esperado


def test_criterio_conjunto_da_bateria():
    def linha(ssim, dwt=False, tm=False):
        return {
            "antes": {"trustmark": True, "marca_presente": True},
            "depois": {"trustmark": tm, "marca_presente": dwt},
            "relatorio": {
                "qualidade": {"ssim": ssim},
                "estado": "processado_sem_confirmacao",
                "arquivo_final": {"limpo": True},
            },
            "segundos": 1,
        }

    resumo = consolidar([linha(0.85), linha(0.91, dwt=True), linha(0.91, tm=True), linha(0.92)])
    assert resumo["ambas_antes"] == 4
    assert resumo["ambas_removidas_ssim_acima_085"] == 1
