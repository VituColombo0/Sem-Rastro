"""A referência auxiliar vem da própria entrada, sem acesso aos leitores."""

from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from semrastro import detectores
from semrastro.composicao import _perfis_guiados, _textura, composicoes, propostas
from semrastro.pipeline import COMPLETO, executar
from semrastro.plugins import Resultado
from semrastro.plugins.garantido import Cego, _atenuacao, _atenuacao_luma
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
    assert primeiro["contraste_luma"] == pytest.approx(contraste)
    assert primeiro["ganho_tons"] == pytest.approx(ganho)
    segundo = next(p for _, p in opcoes if p["limite_cor"] != primeiro["limite_cor"])
    assert segundo["limite_cor"] == 18
    assert segundo["ganho_tons"] == 1.0


@pytest.mark.parametrize(
    "passo,cor", [(0, 1.1), (4, 1.1), (5, 1.05), (6, 1.0), (7, 1.0), (24, 1.0)]
)
def test_textura_redistribui_cor_sem_amplificar_detalhe(passo, cor):
    tabuleiro = np.indices((64, 64)).sum(axis=0) % 2
    foto = Image.fromarray((100 + passo * tabuleiro).astype(np.uint8)).convert("RGB")
    guia = foto.copy()
    guia.paste((124, 91, 94), (10, 10, 50, 50))
    opcoes = propostas(foto, guia, guia)
    _, primeiro = next(opcoes)
    _, segundo = next(opcoes)
    assert primeiro["textura_luma"] == pytest.approx(passo, abs=1e-5)
    assert primeiro["ganho_cor"] == pytest.approx(cor)
    assert primeiro["ganho_cor_fina"] + primeiro["ganho_cor"] == pytest.approx(2.9)
    if passo < 6:
        assert segundo["limite_cor"] == primeiro["limite_cor"]
        assert segundo["ganho_cor"] == 1.0
        assert segundo["ganho_cor_fina"] == 1.9
    else:
        assert segundo["limite_cor"] == 18


def test_textura_eixos_e_imagens_estreitas():
    rampa = np.array([[9, 5, 1]], dtype=np.float32)
    assert _textura(rampa) == _textura(rampa.T) == 4.0
    assert _textura(rampa[:, :1]) == 0.0
    assert _textura(np.vstack([rampa, rampa])) == pytest.approx(np.sqrt(8))


def test_cor_suave_reprovada_recupera_opcao_anterior(completo_simulado):
    foto = Image.new("RGB", (64, 64), (120, 120, 120))
    guia = foto.copy()
    guia.paste((126, 118, 115), (8, 8, 56, 56))
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(guia, guia=guia)) as gerar,
        patch("semrastro.plugins.garantido.lpips", side_effect=[0.10, 0.06]),
    ):
        resultado = Cego().aplicar(foto)
    gerar.assert_called_once()
    assert resultado.relatorio["indice_selecionado"] == 1
    assert [t["ganho_cor"] for t in resultado.relatorio["tentativas"]] == [1.1, 1.0]
    assert resultado.relatorio["perfil"]["limite_cor"] == 22


@pytest.mark.parametrize(
    "contraste,ganho", [(32, 0.72), (56, 0.72), (64, 0.70), (72, 0.68), (112, 0.68)]
)
def test_alto_contraste_reduz_so_o_detalhe_do_primeiro_perfil(contraste, ganho):
    foto = Image.new("RGB", (64, 64), (128 - contraste,) * 3)
    for inicio in (16, 48):
        foto.paste((128 + contraste,) * 3, (inicio, 0, inicio + 16, 64))
    guia = foto.copy()
    guia.putpixel((16, 32), (128 - contraste + 80,) * 3)
    opcoes = propostas(foto, guia, guia)
    _, primeiro = next(opcoes)
    _, segundo = next(opcoes)
    assert primeiro["ganho_detalhe"] == pytest.approx(ganho)
    assert primeiro["ganho_tons"] == pytest.approx(0.85)
    assert primeiro["ganho_cor"] == 1.0
    assert segundo["limite_cor"] == 18
    assert segundo["ganho_detalhe"] == 0.57


def test_alto_contraste_em_gradiente_suave_conserva_as_duas_opcoes_de_cor():
    rampa = np.tile(np.arange(256, dtype=np.uint8), (32, 1))
    foto = Image.fromarray(rampa).convert("RGB")
    guia = foto.copy()
    guia.paste((132, 114, 130), (120, 0, 132, 32))
    opcoes = propostas(foto, guia, guia)
    _, suave = next(opcoes)
    _, regular = next(opcoes)
    assert suave["ganho_cor"] == 1.1 and regular["ganho_cor"] == 1.0
    assert suave["ganho_detalhe"] == regular["ganho_detalhe"] == pytest.approx(0.68)


def test_contraste_modera_desvio_da_borda_sem_mudar_entrada():
    desvios = []
    for contraste in (48, 80):
        foto = Image.new("RGB", (96, 64), (128 - contraste,) * 3)
        foto.paste((128 + contraste,) * 3, (48, 0, 96, 64))
        original = foto.tobytes()
        difusao = foto.copy()
        difusao.putpixel((95, 63), (128,) * 3)
        guia = foto.copy()
        guia.putpixel((47, 32), (248 - contraste,) * 3)
        imagem, _ = next(propostas(foto, difusao, guia))
        desvios.append(imagem.getpixel((47, 32))[0] - (128 - contraste))
        assert foto.tobytes() == original
    assert 0 < desvios[1] < desvios[0]


@pytest.mark.parametrize("textura,parcela", [(4.5, 0.084375), (5.5, 0.015625)])
def test_transicao_cubica_conserva_a_soma_dos_ganhos_de_cor(textura, parcela):
    perfis = _perfis_guiados(contraste=64, textura=textura)
    suave, anterior = next(perfis), next(perfis)
    assert suave[:3] == anterior[:3]
    assert suave[3] == pytest.approx(anterior[3] + parcela)
    assert suave[4] == pytest.approx(anterior[4] - parcela)
    assert suave[5] == anterior[5]


@pytest.mark.parametrize("largura", [97, 1100])
def test_residuo_reutilizavel_nao_acumula_arredondamento(largura):
    foto, difusao, guia = cena(largura)
    perfis = composicoes(foto, difusao, guia)
    compor, _ = next(perfis)
    base = compor().tobytes()
    atenuada = compor(0.02).tobytes()
    next(perfis)
    assert base == compor().tobytes() != atenuada
    assert atenuada == compor(0.02).tobytes()
    assert foto.tobytes() == compor(1.0).tobytes()


def test_refinamento_respeita_perfil_e_margem():
    perfil = {"metodo": "multiescala_vae", "limite_cor": 22, "contraste_luma": 60}
    assert _atenuacao({"metodo": "uniforme"}, 0.95, 0.02) == 0
    assert _atenuacao({"metodo": "multiescala"}, 0.95, 0.02) == 0
    assert _atenuacao(perfil, 0.95, 0.06) == 0
    assert _atenuacao(perfil, 0.885, 0.02) == 0
    assert _atenuacao({**perfil, "limite_cor": 11}, 0.95, 0.02) == 0
    assert _atenuacao({**perfil, "limite_cor": 14}, 0.86, 0.02) == 0.004
    teto = _atenuacao(perfil, 0.95, 0.02)
    assert 0.004 < teto <= 0.02
    assert _atenuacao({**perfil, "contraste_luma": 66}, 0.95, 0.02) == teto / 2
    assert _atenuacao({**perfil, "contraste_luma": 72}, 0.95, 0.02) == 0


@pytest.mark.parametrize(
    "distancia,fracao", [(0.05, 1), (0.055, 1), (0.0575, 0.5), (0.06, 0), (0.08, 0)]
)
def test_refinamento_perceptual_desaparece_gradualmente(distancia, fracao):
    perfil = {"metodo": "multiescala_vae", "limite_cor": 22, "contraste_luma": 48}
    assert _atenuacao(perfil, 0.93, distancia) == pytest.approx(0.018 * fracao)


@pytest.mark.parametrize("ssim,fator", [(0.851, 0.0128), (0.8525, 0.008), (0.855, 0), (0.86, 0)])
def test_refinamento_estrutural_recupera_margem_perto_da_meta(ssim, fator):
    perfil = {"metodo": "multiescala_vae", "limite_cor": 22, "contraste_luma": 48}
    assert _atenuacao(perfil, ssim, 0.08) == pytest.approx(fator)
    assert _atenuacao({**perfil, "contraste_luma": 66}, ssim, 0.08) == pytest.approx(fator / 2)
    assert _atenuacao({**perfil, "limite_cor": 11}, ssim, 0.08) == 0
    assert _atenuacao({"metodo": "uniforme"}, ssim, 0.08) == 0


def test_refinamentos_sobrepostos_nao_somam_atenuacoes():
    perfil = {"metodo": "multiescala_vae", "limite_cor": 18, "contraste_luma": 48}
    assert _atenuacao(perfil, 0.8525, 0.04) == pytest.approx(0.008)
    assert _atenuacao(perfil, 0.8545, 0.04) == pytest.approx(0.004)


@pytest.mark.parametrize(
    "textura,contraste,fator",
    [
        (12, 48, 0),
        (14, 48, 0.008),
        (16, 48, 0.016),
        (6, 96, 0),
        (6, 104, 0.008),
        (6, 112, 0.016),
        (14, 104, 0.008),
        (40, 120, 0.016),
    ],
)
def test_textura_e_contraste_compartilham_o_mesmo_refinamento(textura, contraste, fator):
    perfil = dict(
        metodo="multiescala_vae", limite_cor=22, textura_luma=textura, contraste_luma=contraste
    )
    assert _atenuacao(perfil, 0.88, 0.08) == pytest.approx(fator)
    for limite in (18, 14, 11):
        assert _atenuacao({**perfil, "limite_cor": limite}, 0.88, 0.08) == 0


@pytest.mark.parametrize(
    "ssim,distancia,fator",
    [
        (0.8525, 0.08, 0.008),
        (0.855, 0.08, 0.0),
        (0.8575, 0.08, 0.008),
        (0.86, 0.08, 0.016),
        (0.93, 0.035, 0.018),
        (0.93, 0.0375, 0.017),
        (0.93, 0.040, 0.016),
    ],
)
def test_perfil_texturizado_interpola_sem_somar_a_margem_anterior(ssim, distancia, fator):
    perfil = dict(metodo="multiescala_vae", limite_cor=22, textura_luma=20, contraste_luma=48)
    assert _atenuacao(perfil, ssim, distancia) == pytest.approx(fator)


@pytest.mark.parametrize(
    "ssim,forte,moderado",
    [
        (0.895, 0.004, 0.004),
        (0.8975, 0.0075, 0.004),
        (0.900, 0.018, 0.004),
        (0.905, 0.018, 0.011),
        (0.910, 0.018, 0.018),
    ],
)
def test_transicao_quadratica_restrita_ao_perfil_forte(ssim, forte, moderado):
    perfil = dict(metodo="multiescala_vae", limite_cor=22, contraste_luma=48, textura_luma=6)
    assert _atenuacao(perfil, ssim, 0.05) == pytest.approx(forte)
    assert _atenuacao(perfil, ssim, 0.0575) == pytest.approx(forte / 2)
    for limite in (14, 18):
        assert _atenuacao({**perfil, "limite_cor": limite}, ssim, 0.05) == pytest.approx(moderado)


@pytest.mark.parametrize("distancia,peso", [(0.03, 0), (0.035, 0), (0.0375, 0.5), (0.04, 1)])
def test_lpips_modula_antecipacao_no_perfil_regular(distancia, peso):
    perfil = dict(metodo="multiescala_vae", limite_cor=22, contraste_luma=48, textura_luma=8)
    assert _atenuacao(perfil, 0.885, distancia) == 0
    assert _atenuacao(perfil, 0.8875, distancia) == pytest.approx(0.004 * 0.5**1.5)
    assert _atenuacao(perfil, 0.890, distancia) == pytest.approx(0.004)
    assert _atenuacao(perfil, 0.905, distancia) == pytest.approx(0.011 + 0.007 * peso)


@pytest.mark.parametrize("ssim,esperado", [(0.8875, 0.002), (0.8975, 0.004), (0.905, 0.011)])
def test_perfil_com_reforco_de_cor_preserva_a_transicao_linear(ssim, esperado):
    x = np.indices((64, 64)).sum(axis=0) % 2
    foto = Image.fromarray((100 + 5 * x).astype(np.uint8)).convert("RGB")
    guia = foto.copy()
    guia.paste((130, 118, 121), (4, 4, 32, 32))
    propostas_guiadas = composicoes(foto, guia, guia)
    _, suave = next(propostas_guiadas)
    _, regular = next(propostas_guiadas)
    assert suave["ganho_cor"] > regular["ganho_cor"] == 1.0
    assert _atenuacao(suave, ssim, 0.05) == pytest.approx(esperado)
    if ssim > 0.895:
        assert _atenuacao(regular, ssim, 0.05) > esperado


@pytest.mark.parametrize(
    "ssim,distancia,textura,fator",
    [
        (0.88, 0.080, 6, 0.0),
        (0.88, 0.085, 6, 0.006),
        (0.88, 0.090, 6, 0.012),
        (0.88, 0.099, 6, 0.012),
        (0.88, 0.090, 14, 0.012),
        (0.88, 0.090, 16, 0.016),
        (0.8575, 0.090, 6, 0.006),
        (0.855, 0.090, 6, 0.0),
        (0.8525, 0.090, 6, 0.008),
    ],
)
def test_protecao_perto_do_teto_lpips_respeita_ssim_e_textura(ssim, distancia, textura, fator):
    perfil = dict(metodo="multiescala_vae", limite_cor=22, contraste_luma=48, textura_luma=textura)
    assert _atenuacao(perfil, ssim, distancia) == pytest.approx(fator)
    if ssim >= 0.855:
        for limite in (14, 18):
            assert _atenuacao({**perfil, "limite_cor": limite}, ssim, distancia) == 0


@pytest.mark.parametrize("distancia", [0.08, 0.10])
def test_margem_estrutural_respeita_os_limites_e_o_guia(completo_simulado, distancia):
    foto, difusao, guia = cena()
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(difusao, guia=guia)) as gerar,
        patch("semrastro.plugins.garantido.lpips", side_effect=[0.09, distancia]),
        patch(
            "semrastro.plugins.garantido.qualidade",
            side_effect=[
                {"ssim": 0.8525, "pixels_identicos": False},
                {"ssim": 0.854, "pixels_identicos": False},
            ],
        ),
        patch.object(detectores, "medir_trustmark") as leitor,
    ):
        rel = Cego().aplicar(foto).relatorio
    gerar.assert_called_once()
    leitor.assert_not_called()
    assert rel["tentativas"][1]["atenuacao"] > 0
    assert rel["tentativas"][1]["atingiu_meta"] is (distancia < 0.10)
    assert rel["indice_selecionado"] == (1 if distancia < 0.10 else 0)


@pytest.mark.parametrize(
    "ssim,distancia,identica,indice",
    [
        (0.96, 0.03, False, 1),
        (0.95, 0.03, False, 0),
        (0.96, 0.04, False, 0),
        (0.96, 0.05, False, 0),
        (0.85, 0.03, False, 0),
        (0.96, 0.10, False, 0),
        (1.00, 0.00, True, 0),
    ],
)
def test_refinamento_exige_melhora_nas_duas_metricas(
    completo_simulado, ssim, distancia, identica, indice
):
    foto, difusao, guia = cena()
    compor, perfil = next(composicoes(foto, difusao, guia))
    fator = _atenuacao(perfil, 0.95, 0.04)
    assert fator > 0
    foto.putalpha(123)
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(difusao, guia=guia)) as gerar,
        patch("semrastro.plugins.garantido.lpips", side_effect=[0.04, distancia]),
        patch(
            "semrastro.plugins.garantido.qualidade",
            side_effect=[
                {"ssim": 0.95, "pixels_identicos": False},
                {"ssim": ssim, "pixels_identicos": identica},
            ],
        ),
        patch.object(detectores, "medir_trustmark") as leitor,
    ):
        saida = Cego().aplicar(foto)
    gerar.assert_called_once()
    leitor.assert_not_called()
    rel = saida.relatorio
    assert rel["indice_selecionado"] == indice
    assert rel["tentativas"][1]["atenuacao"] == fator
    assert ("atenuacao" in rel["perfil"]) == bool(indice)
    assert saida.imagem.getchannel("A").getextrema() == (123, 123)
    assert saida.imagem.convert("RGB").tobytes() == compor(fator if indice else 0).tobytes()


@pytest.mark.parametrize(
    "contraste,textura,ssim,esperado",
    [
        (56, 16, 0.88, 0),
        (72, 16, 0.88, 0),
        (64, 12, 0.88, 0),
        (64, 16, 0.88, 0.15),
        (64, 16, 0.90, 0),
        (60, 14, 0.895, 0.15 * 0.75 * 0.5 * 0.5),
        (68, 14, 0.895, 0.15 * 0.75 * 0.5 * 0.5),
    ],
)
def test_protecao_de_luma_depende_da_textura_e_da_margem(contraste, textura, ssim, esperado):
    perfil = dict(
        metodo="multiescala_vae", limite_cor=22, contraste_luma=contraste, textura_luma=textura
    )
    assert _atenuacao_luma(perfil, ssim) == pytest.approx(esperado)
    assert _atenuacao_luma({**perfil, "limite_cor": 18}, ssim) == 0
    assert _atenuacao_luma({"metodo": "uniforme"}, ssim) == 0


@pytest.mark.parametrize("largura", [97, 1100])
def test_recuo_de_luma_mantem_cor_e_reutiliza_o_residuo(largura):
    foto, difusao, guia = cena(largura)
    compor, _ = next(composicoes(foto, difusao, guia))
    base = compor()
    ajuste = compor(0.01, atenuacao_luma=0.15)
    assert ajuste.size == foto.size and ajuste.tobytes() != compor(0.01).tobytes()
    assert base.tobytes() == compor().tobytes()
    assert ajuste.tobytes() == compor(0.01, atenuacao_luma=0.15).tobytes()
    # Sem variação cromática, recuar toda a luminância recupera a entrada.
    cinza = foto.convert("L").convert("RGB")
    referencia = guia.convert("L").convert("RGB")
    fn, _ = next(composicoes(cinza, referencia, referencia))
    assert fn(atenuacao_luma=1.0).tobytes() == cinza.tobytes()


def test_luma_nao_altera_um_residuo_so_de_cor():
    foto = Image.new("RGB", (96, 96), (120, 120, 120))
    guia = foto.copy()
    # A diferença satisfaz 299 * 15 - 587 * 9 + 114 * 7 == 0.
    guia.paste((135, 111, 127), (16, 16, 80, 80))
    compor, _ = next(composicoes(foto, guia, guia))
    assert compor().tobytes() != foto.tobytes()
    assert compor().tobytes() == compor(atenuacao_luma=1.0).tobytes()


@pytest.mark.parametrize("lpips_local,selecionado", [(0.099, 8), (0.10, 5)])
def test_cor_local_apos_reprovar_perfis_fortes(completo_simulado, lpips_local, selecionado):
    foto, difusao, guia = cena()
    opcoes = list(propostas(foto, difusao, guia))
    local = next(i for i, (_, perfil) in enumerate(opcoes) if perfil["sigma_cor"] == 2.5)
    assert opcoes[local - 1][1]["limite_cor"] == 7
    assert opcoes[local + 1][1]["limite_cor"] == 5
    assert opcoes[local][0].tobytes() != opcoes[local - 1][0].tobytes()
    medidas = [0.10] * local + [lpips_local, 0.08]
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(difusao, guia=guia)) as gerar,
        patch("semrastro.plugins.garantido.lpips", side_effect=medidas),
        patch.object(detectores, "medir_trustmark") as leitor,
        patch.object(detectores, "medir_dwt") as dwt,
    ):
        resultado = Cego().aplicar(foto)
    gerar.assert_called_once()
    leitor.assert_not_called()
    dwt.assert_not_called()
    rel = resultado.relatorio
    assert rel["perfil"]["limite_cor"] == selecionado
    assert rel["indice_selecionado"] == local + (lpips_local == 0.10)
    assert resultado.imagem.tobytes() == opcoes[rel["indice_selecionado"]][0].tobytes()


@pytest.mark.parametrize("lpips_novo,aceito", [(0.07, True), (0.08, False)])
def test_refinamento_com_luma_exige_melhora_e_preserva_alfa(completo_simulado, lpips_novo, aceito):
    # O tabuleiro produz contraste de 64 e textura suficiente nos dois eixos.
    tabuleiro = np.indices((96, 96)).sum(axis=0) % 2
    foto = Image.fromarray((64 + 128 * tabuleiro).astype(np.uint8)).convert("RGB")
    guia = foto.point(lambda a: 24 + a * 0.8)
    compor, perfil = next(composicoes(foto, guia, guia))
    fator = _atenuacao(perfil, 0.88, 0.08)
    luma = _atenuacao_luma(perfil, 0.88)
    assert fator > 0 and luma > 0
    foto.putalpha(67)
    with (
        patch.object(Regeneracao, "aplicar", return_value=Resultado(guia, guia=guia)) as gerar,
        patch("semrastro.plugins.garantido.lpips", side_effect=[0.08, lpips_novo]),
        patch(
            "semrastro.plugins.garantido.qualidade",
            side_effect=[
                {"ssim": 0.88, "pixels_identicos": False},
                {"ssim": 0.90, "pixels_identicos": False},
            ],
        ),
    ):
        saida = Cego().aplicar(foto)
    gerar.assert_called_once()
    assert ("atenuacao_luma" in saida.relatorio["perfil"]) is aceito
    alvo = compor(fator, atenuacao_luma=luma) if aceito else compor()
    assert saida.imagem.convert("RGB").tobytes() == alvo.tobytes()
    assert saida.imagem.getchannel("A").getextrema() == (67, 67)
