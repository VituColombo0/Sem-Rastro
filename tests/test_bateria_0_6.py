"""Metodologia da bateria: ressincronização, valores-p, pareada, separação e cargas."""

import json
import sys
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("cv2")

from bateria import espectro, pareada, prova  # noqa: E402
from bateria import ressincronizar as rs  # noqa: E402
from bateria.estatistica import cauda_superior, minimo_para_taxa, p_bicaudal  # noqa: E402
from semrastro import detectores  # noqa: E402
from semrastro.pipeline import COMPLETO  # noqa: E402
from semrastro.plugins.dessincronizar import Dessincronizar  # noqa: E402

# Grade pequena dentro da faixa publicada, para os testes rodarem em segundos.
GRADE = {
    "angulos": [-0.8, -0.7, -0.6, -0.5, 0.5, 0.6, 0.7, 0.8],
    "zooms": [1.02, 1.025, 1.03],
    "deslocamentos": [-1.0, 0.0, 1.0],
}


def _foto(seed, lado=256):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (32, 32, 3), dtype=np.uint8)
    return Image.fromarray(base).resize((lado, lado), Image.BICUBIC)


def _bits(seed, n=32):
    return np.random.default_rng(seed).integers(0, 2, n).astype(np.uint8)


# bateria-02: a marca espectral só fica desalinhada e volta com uma busca em grade.


def test_grade_cobre_faixa_publicada_com_margem_e_identidade():
    grade = rs.grade_publicada()
    p = Dessincronizar.parametros
    modulos = sorted({abs(a) for a in grade["angulos"]})
    assert modulos[0] < p["angulo_min"] and modulos[-1] > p["angulo_max"]
    assert min(grade["zooms"]) < p["zoom_min"] and max(grade["zooms"]) > p["zoom_max"]
    assert max(grade["deslocamentos"]) + rs.PASSO_DESLOCAMENTO / 2 > p["deslocamento_max"]
    assert any(a < 0 for a in grade["angulos"]) and any(a > 0 for a in grade["angulos"])
    lista = rs.pontos(grade)
    assert lista[0] == (0.0, 1.0, 0.0, 0.0) and len(set(lista)) == len(lista)


def test_desfazer_inverte_o_plugin():
    img = _foto(3)
    bits = _bits(5)
    marcada = espectro.marcar(img, bits)
    plugin = Dessincronizar(semente=11)
    saida = plugin.aplicar(marcada).imagem
    assert (espectro.ler(saida, 32) == bits).mean() < prova.LIMIAR
    realinhada = rs.desfazer(saida, *plugin._sorteio(marcada))
    assert (espectro.ler(realinhada, 32) == bits).mean() >= prova.LIMIAR


@pytest.mark.parametrize("semente", [0, 1, 2])
def test_busca_cega_recupera_marca_que_o_leitor_simples_perde(semente):
    img = _foto(3)
    bits = _bits(5)
    plugin = Dessincronizar(semente=semente)
    saida = plugin.aplicar(espectro.marcar(img, bits)).imagem
    nula = plugin.aplicar(img).imagem
    leitor = rs.Ressincronizador(GRADE)
    marcada = leitor.buscar("espectro", saida, bits)
    assert marcada["acertos_identidade"] < 0.85 * 32
    assert marcada["acertos_max"] >= 0.85 * 32
    nulo = leitor.nulo(
        "espectro", [nula], [np.vstack([bits, rs.cargas_nulas("s", "e", "x", 32, 5)])]
    )
    assert nulo["amostras"] == 6 and nulo["limiar"] < marcada["estatistica"]
    decisao = rs.decidir(marcada, nulo)
    assert decisao["detectada"] and decisao["p_empirico"] == 1 / 7
    assert decisao["p_bonferroni"] < 1e-3


def test_cargas_do_nulo_sao_reproduziveis_e_variadas():
    a = rs.cargas_nulas("s", "espectro", "x", 32, 4)
    assert np.array_equal(a, rs.cargas_nulas("s", "espectro", "x", 32, 4))
    assert not np.array_equal(a, rs.cargas_nulas("s", "espectro", "y", 32, 4))
    assert len({row.tobytes() for row in a}) == 4


def test_leitura_em_varios_processos_igual_a_sequencial():
    img = Dessincronizar(semente=3).aplicar(espectro.marcar(_foto(4), _bits(6))).imagem
    grade = {"angulos": [-0.6, 0.6], "zooms": [1.025], "deslocamentos": [0.0, 1.0]}
    sequencial = rs.Ressincronizador(grade).ler_grade("espectro", img, 32)
    with rs.Ressincronizador(grade, processos=2) as paralelo:
        assert np.array_equal(paralelo.ler_grade("espectro", img, 32), sequencial)


def _ensaio_espectro():
    return prova.Ensaio("espectro", None)


def test_prova_nao_conta_como_removida_a_marca_recuperada(tmp_path, monkeypatch):
    monkeypatch.setattr("bateria.prova.lpips", lambda a, b: 0.02)
    img = _foto(3)
    bits = _bits(5)
    ensaio = _ensaio_espectro()
    params = prova.parametros_caso(None, prova.SEM_DIFUSAO, "s", "espectro", "f")
    nula = prova.processar(img, prova.SEM_DIFUSAO, params)[0].imagem
    leitor = rs.Ressincronizador(GRADE)
    nulo = leitor.nulo("espectro", [nula], [np.vstack([bits, rs.cargas_nulas("s", "e", "f", 32)])])
    caso = prova.avaliar(ensaio, img, bits, tmp_path, prova.SEM_DIFUSAO, params, leitor, nulo, nula)
    # O leitor simples deixa de ler, mas a busca em grade encontra a marca.
    assert caso["valida"] and not prova.sinal(caso["depois"])
    assert caso["ressincronizado"]["detectada"]
    assert not caso["atingiu_criterio"]
    assert caso["controle_saida"]["acertos"] < 0.85 * 32
    complemento = prova.complementar([caso], nulo)
    assert complemento["ressincronizacao"]["detectadas_entre_validas"] == 1
    assert prova.consolidar([caso])["marca_inserida_removida"] == 1


# bateria-04: valores-p e distribuição de acertos, não só o limiar de 85%.


def test_correspondencia_registra_valores_p():
    leitura = prova.correspondencia(np.zeros(32), np.array([0] * 27 + [1] * 5))
    assert not leitura["positivo"]
    assert leitura["p_valor"] == pytest.approx(cauda_superior(32, 27))
    assert leitura["p_valor"] < 1e-4 and leitura["p_bicaudal"] == pytest.approx(
        2 * leitura["p_valor"]
    )
    assert prova.correspondencia(np.zeros(32), np.ones(32))["p_valor_inversao"] == 2**-32


def test_binomial_confere_com_os_numeros_da_auditoria():
    assert cauda_superior(32, 28) == pytest.approx(9.6e-6, rel=0.02)
    assert cauda_superior(48, 41) == pytest.approx(3.1e-7, rel=0.05)
    assert minimo_para_taxa(48, 1e-4) == 38
    assert p_bicaudal(10, 5) == 1.0
    with pytest.raises(ValueError):
        cauda_superior(8, 9)


def _linha(acertos, controle, n=48, valida=True):
    def leitura(a):
        return prova.correspondencia(np.zeros(n), np.array([0] * a + [1] * (n - a)))

    return {
        "valida": valida,
        "antes": leitura(n),
        "depois": leitura(acertos),
        "controle": leitura(controle),
    }


def test_estatisticas_bits_mostram_sinal_residual_abaixo_do_limiar():
    linhas = [_linha(39, 25), _linha(39, 29), _linha(24, 22), _linha(20, 24, valida=False)]
    estat = prova.estatisticas_bits(linhas)
    assert estat["acertos_depois_validas"] == [24, 39, 39]
    assert estat["residuo_acima_do_acaso_p001"] == 2
    assert estat["acima_do_maior_controle"] == 2
    taxa = estat["por_taxa_falso_positivo"]["0.0001"]
    assert taxa["minimo_acertos_ou_erros"] == 38
    assert taxa["saidas_validas_detectadas"] == 2 and taxa["controles_detectados"] == 0
    assert estat["por_taxa_falso_positivo"]["1e-06"]["saidas_validas_detectadas"] == 0
    # No veredito antigo, as três saídas contam como removidas.
    assert (
        prova.consolidar(
            [
                {
                    **item,
                    "relatorio": {"qualidade": {"ssim": 0.9, "lpips": 0.05}},
                    "lpips_fonte": 0.1,
                    "atingiu_criterio": False,
                }
                for item in linhas
            ]
        )["marca_inserida_removida"]
        == 3
    )


# bateria-06: a pareada mede contra a mesma referência geométrica do pipeline.


def _medida_completa(monkeypatch, completo_simulado, entrada, params):
    monkeypatch.setattr(
        detectores,
        "medir_trustmark",
        lambda _: {"estado": "nao_detectado", "leituras": {"cpu": False}},
    )
    monkeypatch.setattr(
        detectores, "medir_dwt", lambda _: {"estado": "nao_detectado", "bits_ok_pct": 50}
    )
    return prova.processar(entrada, COMPLETO, params)


def test_pareada_confere_modo_completo_com_dessincronizar(monkeypatch, completo_simulado):
    entrada = _foto(8, 128)
    params = prova.parametros_caso(None, COMPLETO, "s", "rivagan", "f")
    saida, medida = _medida_completa(monkeypatch, completo_simulado, entrada, params)
    assert medida["relatorio"]["referencia"]["geometria_alterada"]
    monkeypatch.setattr(pareada, "lpips", lambda *_: 0.02)
    monkeypatch.setattr(pareada, "_reler", lambda _: {"cpu1": [False] * 3, "cuda": [False] * 3})
    ensaio = type(
        "E", (), {"familia": "rivagan", "conferir": lambda self, *_: {"positivo": False}}
    )()
    referencia = prova.referencia_pipeline(entrada, COMPLETO, params)
    item = pareada._conferir(
        entrada, saida.imagem, medida, 0.02, "cpu", ensaio, None, referencia, None, params
    )
    assert item["ssim_conferencia"] == medida["relatorio"]["qualidade"]["ssim"]
    assert item["aprovada"]
    # Sem refazer a geometria, a conferência acusa divergência em todo caso.
    with pytest.raises(ValueError, match="Métricas divergentes"):
        pareada._conferir(
            entrada, saida.imagem, medida, 0.02, "cpu", ensaio, None, None, None, params
        )
    # A semente da difusão faz parte dos parâmetros conferidos.
    with pytest.raises(ValueError, match="Modo ou versão"):
        pareada._conferir(entrada, saida.imagem, medida, 0.02, "cpu", ensaio, None, referencia)


def test_caso_refaz_referencia_com_semente_gravada(tmp_path):
    entrada = _foto(9, 128)
    params = prova.parametros_caso({"cego": {"forca": 0.2}}, COMPLETO, "s", "dwt_novo", "f")
    assert params["cego"] == {
        "forca": 0.2,
        "semente": prova.semente_caso("s", "cego", "dwt_novo", "f"),
    }
    assert params["dessincronizar"]["semente"] == prova.semente_geometria("s", "dwt_novo", "f")
    assert params["dessincronizar"]["semente"] != params["cego"]["semente"]
    assert params != prova.parametros_caso(None, COMPLETO, "s", "rivagan", "f")
    assert set(prova.parametros_caso(None, prova.CEGO, "s", "rivagan", "f")) == {"cego"}
    fixa = prova.parametros_caso({"cego": {"semente": 7}}, prova.CEGO, "s", "rivagan", "f")
    assert fixa == {"cego": {"semente": 7}}
    entrada.save(tmp_path / "entrada.png")
    dados = (tmp_path / "entrada.png").read_bytes()
    caso = pareada.Caso(
        "dwt_novo",
        tmp_path / "f.png",
        tmp_path,
        {"entrada_sha256": sha256(dados).hexdigest()},
        COMPLETO,
        params,
    )
    monkeypatch_png = pareada._png
    try:
        pareada._png = lambda caminho, _: Image.open(caminho).copy()
        ref = caso.referencia()
    finally:
        pareada._png = monkeypatch_png
    esperado = Dessincronizar(**params["dessincronizar"]).aplicar(entrada).imagem
    assert ref.tobytes() == esperado.tobytes() != entrada.tobytes()


def test_pareada_recusa_prova_sem_difusao_e_aceita_campos_novos():
    base = {
        "familias": ["rivagan"],
        "fontes": [{"arquivo": "a", "sha256": "h", "sha256_rgb512": "i"}],
        "lado": 512,
        "semente": "x",
        "ssim_exclusivo": 0.85,
        "lpips_exclusivo": 0.1,
        "limiar_bits_inclusivo": 0.85,
        "rejeitar_mensagem_invertida": True,
        "pesos_stable_signature": prova.ARQUIVOS,
    }
    pareada._protocolo(base)
    pareada._protocolo({**base, "etapas": list(COMPLETO), "versao_carga": 2})
    with pytest.raises(ValueError, match="difusão"):
        pareada._protocolo({**base, "etapas": list(prova.SEM_DIFUSAO)})
    with pytest.raises(ValueError):
        pareada._protocolo({**base, "versao_carga": 3})


def test_leitura_nova_confere_com_registro_antigo():
    nova = prova.correspondencia(np.zeros(32), np.zeros(32))
    antiga = {k: nova[k] for k in ("bits", "acertos", "fracao", "positivo", "invertida")}
    assert pareada._mesma_leitura(nova, antiga)
    assert not pareada._mesma_leitura(antiga, nova)
    assert not pareada._mesma_leitura(nova, {**antiga, "acertos": 31})


# bateria-07: separação conferida contra o histórico e registrada no protocolo.


def _imagens(pasta, cores):
    pasta.mkdir(parents=True, exist_ok=True)
    for i, cor in enumerate(cores):
        Image.new("RGB", (64, 64), cor).save(pasta / f"f{i}.png")


def test_separacao_recusa_fonte_do_historico(tmp_path):
    _imagens(tmp_path / "dev", [(1, 2, 3)])
    _imagens(tmp_path / "prova", [(9, 9, 9), (7, 7, 7)])
    usada = sha256((tmp_path / "prova" / "f1.png").read_bytes()).hexdigest()
    execucao = tmp_path / "execucoes" / "cego-antigo"
    execucao.mkdir(parents=True)
    (execucao / "amostras.json").write_text(json.dumps([{"arquivo": "x.png", "fonte": usada}]))
    with pytest.raises(ValueError, match="histórico"):
        prova.preparar(tmp_path / "prova", tmp_path / "dev", [tmp_path / "execucoes"])
    # Com limite, só a primeira fonte entra e a conferência passa.
    fontes, registro = prova.preparar_com_registro(
        tmp_path / "prova", tmp_path / "dev", [tmp_path / "execucoes"], limite=1
    )
    assert [f.name for f, _ in fontes] == ["f0.png"]
    assert registro["desenvolvimento"] == [str(tmp_path / "dev")]
    assert registro["historico"] == {"pastas": [str(tmp_path / "execucoes")], "arquivos": 1}
    assert usada in registro["hashes_historico"]
    dev = sha256((tmp_path / "dev" / "f0.png").read_bytes()).hexdigest()
    assert dev in registro["hashes_desenvolvimento"]


def test_prova_rapida_em_cpu_registra_protocolo(tmp_path, monkeypatch):
    _imagens(tmp_path / "dev", [(1, 2, 3)])
    fontes = tmp_path / "fontes"
    fontes.mkdir()
    for i in range(3):
        _foto(20 + i, 512).save(fontes / f"fonte_{i}.png")
    monkeypatch.setattr("bateria.prova.lpips", lambda a, b: 0.02)
    monkeypatch.setattr(rs, "grade_publicada", lambda parametros=None: GRADE)
    saida = tmp_path / "execucoes"
    argv = [
        "prova",
        str(fontes),
        "--desenvolvimento",
        str(tmp_path / "dev"),
        "--historico",
        str(saida),
        "--saida",
        str(saida),
        "--familias",
        "espectro",
        "--modo",
        "sem_difusao",
        "--limite",
        "2",
        "--semente",
        "fixa",
        "--processos",
        "1",
        "--mensagens-nulo",
        "3",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    # Sem difusão a marca espectral continua recuperável: a prova reprova (código 3).
    assert prova.main() == 3
    (pasta,) = saida.glob("prova-*")
    protocolo = json.loads((pasta / "protocolo.json").read_text())
    assert protocolo["versao_carga"] == 2 and protocolo["etapas"] == list(prova.SEM_DIFUSAO)
    assert protocolo["limite"] == 2 and len(protocolo["fontes"]) == 2
    assert protocolo["separacao"]["desenvolvimento"] == [str(tmp_path / "dev")]
    assert protocolo["separacao"]["hashes_desenvolvimento"]["quantidade"] == 2
    assert protocolo["ressincronizacao"]["familias"] == ["espectro"]
    separacao = json.loads((pasta / "separacao.json").read_text())
    assert len(separacao["hashes_desenvolvimento"]) == 2
    resumo = json.loads((pasta / "resumo.json").read_text())
    grupo = resumo["grupos"]["espectro"]
    assert grupo["marca_inserida_removida"] == 2 and grupo["atingiram_criterio"] == 0
    rs_resumo = resumo["complementos"]["espectro"]["ressincronizacao"]
    assert rs_resumo["detectadas_entre_validas"] == 2 and rs_resumo["amostras_nulo"] == 8
    linhas = json.loads((pasta / "espectro.json").read_text())
    assert all("semente" in item["parametros"]["dessincronizar"] for item in linhas)
    assert len(list((pasta / "nulo").glob("*/saida.png"))) == 2
    # Rodar de novo com as mesmas fontes: agora elas estão no histórico.
    with pytest.raises(ValueError, match="histórico"):
        prova.main()


# bateria-10: carga DWT com bits uniformes, sem perder a leitura das provas antigas.


def test_carga_dwt_sem_bits_fixos():
    cargas = np.array([prova.carga("s", "dwt_novo", str(i)) for i in range(400)])
    assert cargas.shape == (400, 96)
    frequencia = cargas.mean(axis=0)
    assert frequencia.min() > 0.3 and frequencia.max() < 0.7
    antigas = np.array([prova.carga("s", "dwt_novo", str(i), versao=1) for i in range(400)])
    assert (antigas.mean(axis=0) % 1 == 0).sum() == 24


def test_carga_versao_1_igual_a_antiga():
    digest = sha256(b"s/dwt_dct/x").digest()
    antiga = np.unpackbits(np.frombuffer(digest.hex()[:12].encode("ascii"), np.uint8))
    assert np.array_equal(prova.carga("s", "dwt_dct", "x", versao=1), antiga)
    assert np.array_equal(
        prova.carga("s", "dwt_dct", "x"), np.unpackbits(np.frombuffer(digest[:12], np.uint8))
    )
    assert np.array_equal(prova.carga("s", "rivagan", "x", 1), prova.carga("s", "rivagan", "x"))
    with pytest.raises(ValueError):
        prova.carga("s", "dwt_dct", "x", versao=3)
