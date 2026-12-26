from PIL import Image

from bateria.arquivos_reais import contagem
from bateria.rodar import taxas
from semrastro.experimentos import medir, nova_execucao, resumo_tempo


def test_medidas_indisponiveis():
    assert contagem([{"p": None}, {"p": 0.9}, {"p": 0.5}], "p") == {
        "positivos": 1,
        "validos": 2,
        "ausentes": 1,
    }
    dados = [
        {"antes": {"dwt": True}, "depois": {"dwt": True}},
        {"antes": {"dwt": False}, "depois": {"dwt": False}},
    ]
    assert taxas(dados, "dwt")["fracao_condicional"] == 0
    assert taxas(dados[1:], "dwt")["fracao_condicional"] is None


def test_primeira_separada_e_destino_novo(tmp_path):
    destino = tmp_path / "dados" / "execucoes"
    p = nova_execucao(destino, "teste")
    q = nova_execucao(destino, "teste")
    assert p != q and (p / "ambiente.json").exists()
    tempos = resumo_tempo([{"segundos": x} for x in [100, 1, 2, 3]])
    assert tempos["mediana_s"] == 2 and tempos["p95_s"] < 4
    img = Image.new("RGB", (40, 32))
    # ruido_camera sorteia a semente a cada chamada; metadados é determinístico.
    assert medir(img, "metadados")[1]["saida_sha256"] == medir(img, "metadados")[1]["saida_sha256"]
