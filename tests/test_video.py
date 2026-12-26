"""Vídeo: ffmpeg real e regeneração trocada por uma função barata (sem modelo nem GPU)."""

import json
import shutil
import subprocess
from fractions import Fraction

import numpy as np
import pytest
from PIL import Image

from semrastro import video
from semrastro.plugins import Resultado

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg/ffprobe ausentes"
)


class Falsa(video.Regeneracao):
    """Valida os parâmetros como a original; no lugar da difusão, soma 3 a cada canal."""

    sementes = None

    @classmethod
    def faltantes(cls):
        return []

    def aplicar(self, imagem):
        Falsa.sementes.append(self.params["semente"])
        dados = np.clip(np.asarray(imagem.convert("RGB")).astype(int) + 3, 0, 255)
        return Resultado(
            Image.fromarray(dados.astype(np.uint8)), {"semente": self.params["semente"]}
        )


@pytest.fixture(autouse=True)
def regeneracao_falsa(monkeypatch):
    Falsa.sementes = []
    monkeypatch.setattr(video, "Regeneracao", Falsa)


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def _probe(caminho):
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_format"]
        + ["-of", "json", str(caminho)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    dados = json.loads(res.stdout)
    return {s["codec_type"]: s for s in dados["streams"]}, dados


def _quadros(caminho, w, h):
    cru = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(caminho), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(cru, np.uint8).reshape(-1, h, w, 3)


@pytest.fixture
def clipe(tmp_path):
    """Cena parada (qualquer tremor é da transformação), com áudio e metadados."""
    pasta = tmp_path / "in"
    pasta.mkdir()
    _ffmpeg("-f", "lavfi", "-i", "mandelbrot=size=192x128:rate=1", "-frames:v", "1",
            tmp_path / "q.png")  # fmt: skip
    _ffmpeg("-loop", "1", "-framerate", "24000/1001", "-i", tmp_path / "q.png", "-f", "lavfi",
            "-i", "sine=f=440", "-t", "1", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-metadata", "comment=GeradorIA", pasta / "a.mp4")  # fmt: skip
    return pasta / "a.mp4"


def test_mantem_audio_quadros_e_fps_e_tira_metadados(clipe, tmp_path):
    antes, _ = _probe(clipe)
    r = video.processar_video(clipe, tmp_path / "s.mp4")
    depois, dados = _probe(tmp_path / "s.mp4")
    assert r["ok"] and r["quadros"] == int(antes["video"]["nb_read_frames"]) > 10
    assert depois["video"]["nb_read_frames"] == antes["video"]["nb_read_frames"]
    assert Fraction(depois["video"]["avg_frame_rate"]) == Fraction(24000, 1001)
    assert depois["audio"]["codec_name"] == "aac"
    assert abs(float(depois["audio"]["duration"]) - float(antes["audio"]["duration"])) < 0.1
    bruto = (tmp_path / "s.mp4").read_bytes()
    assert b"GeradorIA" not in bruto and b"x264 - core" not in bruto
    assert "comment" not in dados["format"].get("tags", {})
    assert not list(tmp_path.glob(".semrastro-video-*"))


def test_mesma_geometria_em_todos_os_quadros(clipe, tmp_path):
    video.processar_video(clipe, tmp_path / "s.mp4")
    q = _quadros(tmp_path / "s.mp4", 192, 128).astype(float)
    assert np.abs(np.diff(q, axis=0)).mean() < 1.0  # não treme
    original = _quadros(clipe, 192, 128).astype(float)
    assert np.abs(q[0] - original[0]).mean() > 4.0  # e a imagem foi deslocada
    assert len(Falsa.sementes) == len(q) and len(set(Falsa.sementes)) == 1


def test_sementes_mudam_por_video_e_nao_vao_para_o_relatorio(clipe, tmp_path):
    a = video.processar_video(clipe, tmp_path / "a.mp4")
    primeira = Falsa.sementes[0]
    video.processar_video(clipe, tmp_path / "b.mp4")
    assert Falsa.sementes[-1] != primeira
    texto = json.dumps(a)
    assert str(primeira) not in texto and '"semente"' not in texto
    assert a["sementes_registradas"] is False


def test_sem_audio_reduz_e_corrige_pixel_nao_quadrado(tmp_path):
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x120:rate=10", "-t", "0.5", "-vf", "setsar=2/1",
            "-c:v", "libx264", tmp_path / "a.mp4")  # fmt: skip
    r = video.processar_video(tmp_path / "a.mp4", tmp_path / "s.mp4", max_lado=256)
    assert r["dimensoes_entrada"] == [320, 120] and r["dimensoes_saida"] == [256, 96]
    fluxos, _ = _probe(tmp_path / "s.mp4")
    assert "audio" not in fluxos and fluxos["video"]["width"] == 256
    assert fluxos["video"].get("sample_aspect_ratio", "1:1") in ("1:1", "0:1")


def test_limites(clipe, tmp_path):
    with pytest.raises(ValueError, match="limite"):
        video.processar_video(clipe, tmp_path / "s.mp4", max_duracao=0.5)
    # Duração declarada mentirosa: o limite também vale na contagem de quadros.
    info = {**video.info_video(clipe), "duracao": None}
    with pytest.raises(ValueError, match="limite"):
        video.processar_video(clipe, tmp_path / "s.mp4", max_duracao=0.5, info=info)
    assert not (tmp_path / "s.mp4").exists() and not list(tmp_path.glob(".semrastro-video-*"))
    (tmp_path / "s.mp4").write_bytes(b"existente")
    with pytest.raises(FileExistsError):
        video.processar_video(clipe, tmp_path / "s.mp4")
    assert (tmp_path / "s.mp4").read_bytes() == b"existente"


def test_erro_no_meio_nao_deixa_saida(clipe, tmp_path, monkeypatch):
    def falha(self, imagem):
        raise RuntimeError("sem memória")

    monkeypatch.setattr(Falsa, "aplicar", falha)
    with pytest.raises(RuntimeError, match="sem memória"):
        video.processar_video(clipe, tmp_path / "s.mp4")
    assert not (tmp_path / "s.mp4").exists() and not list(tmp_path.glob(".semrastro-video-*"))


def test_cli_lote_continua_depois_de_erro_e_troca_nomes(clipe, tmp_path, capsys):
    pasta = clipe.parent
    shutil.copy(clipe, pasta / "sora_01.mp4")
    (pasta / "nota.txt").write_text("não é vídeo", encoding="utf-8")
    _ffmpeg("-stream_loop", "3", "-i", clipe, "-c", "copy", pasta / "longo.mp4")
    assert video.main([str(pasta), str(tmp_path / "s"), "--max-duracao", "2"]) == 1
    rel = json.loads((tmp_path / "s" / "relatorio.json").read_text(encoding="utf-8"))
    assert rel["resumo"] == {"total": 3, "ok": 2, "erros": 1, "ignorados": 1}
    assert {p.name for p in (tmp_path / "s").glob("*.mp4")} == {"a.mp4", "video-0003.mp4"}
    assert str(tmp_path) not in json.dumps(rel)
    assert "ERRO" in capsys.readouterr().out


def test_cli_rapido_nao_toca_nos_pixels(clipe, tmp_path):
    assert video.main(["--rapido", str(clipe), str(tmp_path / "s")]) == 0
    assert not Falsa.sementes
    assert np.array_equal(_quadros(clipe, 192, 128), _quadros(tmp_path / "s" / "a.mp4", 192, 128))
    assert b"GeradorIA" not in (tmp_path / "s" / "a.mp4").read_bytes()


@pytest.mark.parametrize("extra", [["--forca", "2"], ["--max-duracao", "0"], ["--max-lado", "1"]])
def test_cli_parametro_invalido(clipe, tmp_path, extra, capsys):
    assert video.main([str(clipe), str(tmp_path / "s"), *extra]) == 2
    assert "Erro" in capsys.readouterr().err and not (tmp_path / "s").exists()


def test_cli_recusa_o_que_nao_e_video(tmp_path):
    _ffmpeg("-f", "lavfi", "-i", "sine=f=440", "-t", "1", tmp_path / "a.mp3")
    assert video.main([str(tmp_path / "a.mp3"), str(tmp_path / "s")]) == 2


def test_falta_dependencia_explica_o_extra(clipe, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Falsa, "faltantes", classmethod(lambda cls: ["torch"]))
    assert video.main([str(clipe), str(tmp_path / "s")]) == 2
    assert "difusao" in capsys.readouterr().err
