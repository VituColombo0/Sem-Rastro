"""Contratos do arquivo entregue, de execução e da avaliação cega."""

import io
import sys
import zlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from bateria.prova import codigo_saida, correspondencia, preparar
from semrastro import cli, detectores, pipeline
from semrastro.plugins import garantido, regeneracao


def _png(modo="RGB", tamanho=(8, 8)):
    buf = io.BytesIO()
    Image.new(modo, tamanho).save(buf, "PNG")
    return buf.getvalue()


def _bloco(dados, nome=b"IDAT"):
    return (
        len(dados).to_bytes(4, "big") + nome + dados + zlib.crc32(nome + dados).to_bytes(4, "big")
    )


def test_fluxo_png_com_crc_correto():
    original = _png()
    assert original[37:41] == b"IDAT"
    fluxo = original[41:-16]
    a, b = _bloco(fluxo[:3]), _bloco(fluxo[3:])

    def verificar(blocos):
        return detectores.verificar_arquivo(original[:33] + blocos + original[-12:])

    assert verificar(a + b)["limpo"]
    for blocos in [
        _bloco(fluxo[:-3]),
        _bloco(fluxo + b"x"),
        _bloco(fluxo + zlib.compress(b"")),
        _bloco(zlib.compress(bytes(199))),
        _bloco(zlib.compress(bytes(201))),
        _bloco(zlib.compress(bytes(131072))),
        a + _bloco(b"a\0b", b"tEXt") + b,
    ]:
        assert verificar(blocos)["estado"] == "invalido"


@pytest.mark.parametrize("modo", ["1", "L", "I;16", "LA", "RGB", "RGBA"])
def test_png_grande_e_largura_impar(modo):
    assert detectores.verificar_arquivo(_png(modo, (1025, 529)))["limpo"]


@pytest.mark.parametrize(
    "cuda,cpu,estado",
    [
        (False, False, "nao_detectado"),
        (True, False, "detectado"),
        (False, True, "detectado"),
        (False, None, "erro"),
        (False, "False", "erro"),
    ],
)
def test_consenso_de_leitores(monkeypatch, cuda, cpu, estado):
    def modelo(dispositivo=None):
        return SimpleNamespace(
            device=dispositivo or "cuda", decode=lambda _: ("", cpu if dispositivo else cuda, None)
        )

    monkeypatch.setattr(detectores, "modelo_trustmark", modelo)
    r = detectores.medir_trustmark(Image.new("RGB", (32, 32)))
    assert r["estado"] == estado
    if estado != "erro":
        assert r["leituras"] == {"cpu": cpu, "cuda": cuda}


def test_leitor_cpu_nao_repete(monkeypatch):
    modelo = Mock(device="cpu")
    modelo.decode.return_value = ("", False, None)
    monkeypatch.setattr(detectores, "modelo_trustmark", lambda: modelo)
    r = detectores.medir_trustmark(Image.new("RGB", (64, 64)))
    assert r["leituras"] == {"cpu": False}
    modelo.decode.assert_called_once()


def test_dwt_inversao_e_leitura_parcial(monkeypatch):
    esperado = detectores.MARCA_TESTE.encode()
    dec = Mock()
    dec.decode.side_effect = [bytes(v ^ 255 for v in esperado), esperado[:-1]]
    monkeypatch.setitem(
        sys.modules, "imwatermark", SimpleNamespace(WatermarkDecoder=lambda *_: dec)
    )
    monkeypatch.setitem(
        sys.modules, "cv2", SimpleNamespace(cvtColor=lambda a, b: a, COLOR_RGB2BGR=1)
    )
    monkeypatch.setattr(detectores, "version", lambda _: "teste")
    img = Image.new("RGB", (256, 256))
    r = detectores.medir_dwt(img)
    assert r["estado"] == "detectado" and r["invertida"] and r["bits_ok_pct"] == 0
    assert detectores.medir_dwt(img)["estado"] == "erro"


def test_novo_lote_recusa_link(tmp_path, monkeypatch):
    foto, destino, link = (tmp_path / nome for nome in ("foto.png", "real", "link"))
    foto.write_bytes(_png())
    destino.mkdir()
    link.symlink_to(destino, target_is_directory=True)
    monkeypatch.setattr(sys, "argv", ["semrastro", str(foto), str(link), "--novo-lote"])
    assert cli.main() == 2
    assert not list(destino.iterdir())


@pytest.mark.parametrize(
    "etapas,params",
    [
        ({"metadados"}, None),
        ("metadados", []),
        ("metadados", {"metadados": {3: "a"}}),
        ("metadados", {"ruido_camera": {}}),
    ],
)
def test_rejeita_configuracao_ambigua(etapas, params):
    with pytest.raises(ValueError):
        pipeline.planejar(etapas, params)


def test_ssim_estrito_em_todos_os_modos(monkeypatch):
    monkeypatch.setattr(detectores, "qualidade", lambda *_: {"ssim": 0.85})
    r = pipeline.executar(Image.new("RGB", (8, 8)), "metadados").relatorio
    assert not r["qualidade"]["atingiu_meta"]
    assert r["estado"] == "qualidade_abaixo_meta"


def test_nao_guarda_pipeline_com_inicializacao_incompleta(monkeypatch):
    modelo = Mock()
    modelo.vae.enable_tiling.side_effect = RuntimeError("incompleta")
    diffusers = Mock()
    diffusers.AutoPipelineForImage2Image.from_pretrained.return_value.to.return_value = modelo
    monkeypatch.setitem(sys.modules, "diffusers", diffusers)
    monkeypatch.setitem(sys.modules, "torch", Mock())
    monkeypatch.setattr(regeneracao, "_PIPE", {})
    with pytest.raises(RuntimeError, match="incompleta"):
        regeneracao.Regeneracao().aplicar(Image.new("RGB", (512, 512)))
    assert not regeneracao._PIPE
    assert not regeneracao._LOCK.locked()


@pytest.mark.parametrize("limite,ssim", [(14, 0.859), (18, 0.859), (22, 0.918)])
def test_margem_de_textura_continua(limite, ssim):
    def atenuar(textura):
        return garantido._atenuacao(
            dict(
                metodo="multiescala_vae", limite_cor=limite, contraste_luma=25, textura_luma=textura
            ),
            ssim,
            0.065,
        )

    assert [atenuar(t) for t in (5, 6, 6.5, 7, 8)] == pytest.approx([0, 0, 0.006, 0.012, 0.012])
    if limite < 22:
        assert atenuar(16) == 0


def test_prova_recusa_mesmos_pixels_com_outra_codificacao(tmp_path):
    a, b = tmp_path / "dev", tmp_path / "prova"
    a.mkdir()
    b.mkdir()
    Image.new("L", (40, 40), 23).save(a / "dev.png")
    Image.new("RGB", (40, 40), (23,) * 3).save(b / "renomeada.png")
    with pytest.raises(ValueError, match="duplicada"):
        preparar(b, a)


@pytest.mark.parametrize("a,b", [([], []), ([1, 2], [1, 0]), ([0, 1], [0, 2]), ([1], [])])
def test_bits_vazios_ou_invalidos(a, b):
    with pytest.raises(ValueError, match="Bits"):
        correspondencia(a, b)


def test_codigos_da_prova():
    passou = {"validas": 1, "atingiram_criterio": 1}
    falhou = {"validas": 1, "atingiram_criterio": 0}
    vazia = {"validas": 0, "atingiram_criterio": 0}
    assert codigo_saida({"a": passou}, []) == 0
    assert codigo_saida({"a": passou, "b": falhou}, []) == 3
    assert codigo_saida({"a": passou, "b": vazia}, []) == 1
    assert codigo_saida({"a": falhou}, ["erro"]) == 1
    assert codigo_saida({}, []) == 1


def test_dwt_indisponivel_sem_o_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "imwatermark", None)
    monkeypatch.setitem(sys.modules, "cv2", None)
    r = detectores.medir_dwt(Image.new("RGB", (256, 256)))
    assert r["estado"] == "nao_executado"
    assert r["motivo"] == "dependencia_indisponivel"
    assert detectores.inconclusivo(r)
