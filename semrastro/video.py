"""Remove marcas d'água invisíveis de vídeo (Video Seal, PixelSeal e afins) e os metadados.

ENTRADA é um arquivo ou uma pasta (percorrida recursivamente; o tipo é reconhecido pelo
conteúdo). SAIDA é uma pasta nova ou vazia, fora da entrada: nada é sobrescrito. Cada
vídeo sai como MP4 (H.264 + AAC) com o mesmo nome e a mesma estrutura de pastas (nomes
que indicam um gerador de IA viram video-0001.mp4), e SAIDA/relatorio.json traz, por
vídeo, quadros, fps, tempo por quadro, SSIM, cintilação e a limpeza de metadados.

Cada quadro passa por duas etapas do pipeline de imagem:

1. dessincronizar: microrrotação, zoom e deslocamento, com um único sorteio por vídeo
   (a mesma transformação em todos os quadros, então a imagem não treme);
2. regeneracao (sd-turbo, força 0,2): o mesmo ruído latente em todos os quadros, o que
   reduz a cintilação entre quadros.

Os detectores de vídeo somam a leitura de todos os quadros, então mudanças pequenas
quadro a quadro (o modo cego de imagem, por exemplo) não bastam: a soma ainda encontra
a marca. No clipe medido, a regeneração em força 0,2 sobre a imagem dessincronizada
deixou a leitura abaixo do limiar de detecção, com margem pequena (docs/avaliacao.md).

O vídeo é lido do ffmpeg em quadros RGB (sem carregar o arquivo inteiro na memória),
recodificado em H.264 (libx264, yuv420p, crf 18, mesmo fps), com o áudio em AAC, e o
resultado passa pela mesma limpeza do semrastro-meta (metadados, capítulos, C2PA e SEI do
codificador). As sementes são sorteadas por vídeo e não vão para o relatório: quem só
tem a saída não sabe qual transformação desfazer.

Marcas d'água de áudio não são tratadas (o áudio só é recodificado).
--rapido só limpa os metadados (o mesmo que semrastro-meta), sem tocar nos pixels.
"""

from __future__ import annotations

import argparse
import math
import secrets
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from .arquivos import publicar_json
from .cli_meta import main as limpar_metadados
from .cli_meta import nomear
from .outros_formatos import TIPOS, FerramentaAusente, detectar_tipo, limpar_arquivo, sondar
from .plugins.dessincronizar import Dessincronizar
from .plugins.regeneracao import Regeneracao

RELATORIO = "relatorio.json"
EXTENSAO = ".mp4"
FORCA_PADRAO = 0.2
MAX_LADO_PADRAO = 1024
MAX_DURACAO_PADRAO = 600.0
LADO_MINIMO = 64
FPS_MAXIMO = 240
CRF = 18
AMOSTRAS_SSIM = 30
# Suavização temporal do resíduo (saída regenerada - referência alinhada), opcional:
# média móvel só onde a referência quase não muda entre quadros, para não arrastar
# movimento. Medido com Video Seal (960x540, força 0,2): a cintilação extra em áreas
# paradas cai de ~0,9 para ~0,25 nível de cinza, mas a leitura da marca sobe de ~58% para
# ~66% dos bits (volta a ser detectável). Por isso fica desligada por padrão.
SUAVIZACAO_ALFA = 0.6
SUAVIZACAO_TAU = 6.0
# Pixel "parado": a referência muda menos que isto (média dos canais, 0-255) entre quadros.
LIMIAR_PARADO = 2.0


# ---------------------------------------------------------------- sondagem


def _programa(nome):
    caminho = shutil.which(nome)
    if not caminho:
        raise FerramentaAusente(
            f"{nome} não encontrado. Instale o ffmpeg (ex.: sudo apt install ffmpeg) "
            "para processar vídeo."
        )
    return caminho


def _fps(fluxo) -> Fraction:
    for chave in ("avg_frame_rate", "r_frame_rate"):
        try:
            valor = Fraction(fluxo.get(chave) or "0")
        except (ValueError, ZeroDivisionError):
            continue
        if 0 < valor <= FPS_MAXIMO:
            return valor
    raise ValueError("Taxa de quadros ausente ou fora do intervalo (até 240 fps)")


def _rotacao(fluxo) -> int:
    """Rotação de exibição (celulares gravam de pé com a matriz de rotação)."""
    for dado in fluxo.get("side_data_list", []):
        if "rotation" in dado:
            return int(float(dado["rotation"])) % 360
    try:
        return int(fluxo.get("tags", {}).get("rotate", 0)) % 360
    except ValueError:
        return 0


def _duracao(sonda, fluxo) -> float | None:
    for valor in (fluxo.get("duration"), sonda.get("format", {}).get("duration")):
        try:
            d = float(valor)
        except (TypeError, ValueError):
            continue
        if math.isfinite(d) and d > 0:
            return d
    return None


def info_video(caminho, tipo=None) -> dict:
    """Dimensões de exibição, fps, duração e fluxos de um arquivo com vídeo."""
    tipo = tipo or detectar_tipo(caminho)
    if tipo is None or TIPOS[tipo][0] != "midia":
        raise ValueError("Formato não suportado: use um arquivo de vídeo")
    sonda = sondar(caminho, tipo)
    fluxos = sonda.get("streams", [])
    videos = [
        s
        for s in fluxos
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
    ]
    if not videos:
        raise ValueError("Arquivo sem fluxo de vídeo")
    v = videos[0]
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    try:
        # Pixel não quadrado: a saída tem pixels quadrados na proporção de exibição.
        proporcao = Fraction((v.get("sample_aspect_ratio") or "1:1").replace(":", "/"))
        if 0 < proporcao <= 10:
            w = round(w * proporcao)
    except (ValueError, ZeroDivisionError):
        pass
    if _rotacao(v) in (90, 270):
        w, h = h, w  # o ffmpeg gira os quadros ao decodificar
    if min(w, h) < LADO_MINIMO:
        raise ValueError(f"Vídeo pequeno demais (mínimo de {LADO_MINIMO} px por lado)")
    return {
        "tipo": tipo,
        "indice": int(v["index"]),
        "largura": w,
        "altura": h,
        "fps": _fps(v),
        "duracao": _duracao(sonda, v),
        "audios": sum(1 for s in fluxos if s.get("codec_type") == "audio"),
        "legendas": sum(1 for s in fluxos if s.get("codec_type") == "subtitle"),
    }


def dimensoes(largura: int, altura: int, max_lado: int) -> tuple[int, int]:
    """Tamanho de processamento e de saída: lado maior até max_lado, lados pares."""
    f = min(1.0, max_lado / max(largura, altura))
    return max(2, int(largura * f) // 2 * 2), max(2, int(altura * f) // 2 * 2)


def _dispositivo() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:  # torch ausente ou sem bibliotecas CUDA
        return "cpu"


# ---------------------------------------------------------------- medidas


def cintilacao(quadros) -> float | None:
    """Diferença absoluta média entre quadros consecutivos (escala 0-255)."""
    anterior, soma, pares = None, 0.0, 0
    for q in quadros:
        q = np.asarray(q, dtype=np.float32)
        if anterior is not None:
            soma += float(np.abs(q - anterior).mean())
            pares += 1
        anterior = q
    return soma / pares if pares else None


def _ssim(a: np.ndarray, b: np.ndarray) -> float:
    from skimage.metrics import structural_similarity

    if np.array_equal(a, b):
        return 1.0
    janela = min(7, min(a.shape[:2]) // 2 * 2 - 1)
    return float(structural_similarity(a, b, channel_axis=2, win_size=janela, data_range=255))


class _Temporal:
    """Acumula as medidas entre quadros e aplica a suavização do resíduo."""

    def __init__(self, suavizar: bool):
        self.suavizar = suavizar
        self.ref = self.reg = self.out = self.res = self.res_saida = None
        self.somas = {"referencia": 0.0, "regenerada": 0.0, "saida": 0.0, "residuo": 0.0}
        self.parado = {"pixels": 0, "total": 0, "referencia": 0.0, "saida": 0.0}
        self.pares = 0

    def passo(self, ref: np.ndarray, reg: np.ndarray) -> np.ndarray:
        ref_f = ref.astype(np.float32)
        reg_f = reg.astype(np.float32)
        residuo = reg_f - ref_f
        if self.suavizar and self.ref is not None:
            movimento = np.abs(ref_f - self.ref).mean(axis=2, keepdims=True)
            peso = SUAVIZACAO_ALFA * np.exp(-movimento / SUAVIZACAO_TAU)
            residuo += peso * (self.res - residuo)
        out = np.clip(np.rint(ref_f + residuo), 0, 255).astype(np.uint8)
        out_f = out.astype(np.float32)
        if self.ref is not None:
            d_ref = np.abs(ref_f - self.ref)
            d_out = np.abs(out_f - self.out)
            self.somas["referencia"] += float(d_ref.mean())
            self.somas["regenerada"] += float(np.abs(reg_f - self.reg).mean())
            self.somas["saida"] += float(d_out.mean())
            self.somas["residuo"] += float(np.abs((out_f - ref_f) - self.res_saida).mean())
            # Cintilação visível: mudança da saída onde a cena está parada.
            parado = d_ref.mean(axis=2) < LIMIAR_PARADO
            if n := int(parado.sum()):
                self.parado["pixels"] += n
                self.parado["total"] += parado.size
                self.parado["referencia"] += float(d_ref[parado].sum()) / 3
                self.parado["saida"] += float(d_out[parado].sum()) / 3
            self.pares += 1
        self.ref, self.reg, self.out, self.res = ref_f, reg_f, out_f, residuo
        self.res_saida = out_f - ref_f
        return out

    def relatorio(self) -> dict:
        if not self.pares:
            return {"pares": 0}
        m = {k: round(v / self.pares, 3) for k, v in self.somas.items()}
        return {
            "unidade": "diferença absoluta média entre quadros consecutivos (0-255)",
            "pares": self.pares,
            "referencia": m["referencia"],
            "regenerada": m["regenerada"],
            "saida": m["saida"],
            "excesso_saida": round(m["saida"] - m["referencia"], 3),
            "residuo": m["residuo"],
            "areas_paradas": self._parado(),
            "suavizacao": self.suavizar,
        }

    def _parado(self) -> dict:
        p = self.parado
        if not p["pixels"]:
            return {"fracao": 0.0}
        ref, out = p["referencia"] / p["pixels"], p["saida"] / p["pixels"]
        return {
            "fracao": round(p["pixels"] / p["total"], 3),
            "referencia": round(ref, 3),
            "saida": round(out, 3),
            "excesso": round(out - ref, 3),
        }


# ---------------------------------------------------------------- processamento


def _cmd_decodificar(entrada: Path, info: dict, tamanho) -> list:
    demux = TIPOS[info["tipo"]][1]
    w, h = tamanho
    return [
        _programa("ffmpeg"),
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-f",
        demux,
        "-i",
        f"file:{entrada.resolve()}",
        "-map",
        f"0:{info['indice']}",
        "-vf",
        f"fps={info['fps']},scale={w}:{h}:flags=lanczos,format=rgb24",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def _cmd_codificar(entrada: Path, info: dict, tamanho, destino: Path) -> list:
    w, h = tamanho
    cmd = [_programa("ffmpeg"), "-nostdin", "-v", "error", "-y"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}"]
    cmd += ["-r", str(info["fps"]), "-i", "pipe:0"]
    if info["audios"]:
        demux = TIPOS[info["tipo"]][1]
        cmd += ["-protocol_whitelist", "file", "-f", demux, "-i", f"file:{entrada.resolve()}"]
        cmd += ["-map", "0:v:0", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-map", "0:v:0"]
    cmd += [
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        str(CRF),
        "-pix_fmt",
        "yuv420p",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_range",
        "tv",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-fflags",
        "+bitexact",
        "-flags:v",
        "+bitexact",
        "-flags:a",
        "+bitexact",
        "-f",
        "mp4",
        f"file:{destino.resolve()}",
    ]
    return cmd


def _erro_ffmpeg(arquivo: Path, *caminhos) -> str:
    texto = arquivo.read_text(errors="replace").strip() if arquivo.exists() else ""
    for c in caminhos:
        c = Path(c)
        texto = texto.replace(str(c.resolve()), c.name).replace(str(c), c.name)
    return texto[-500:]


def _encerrar(proc):
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait()


def _etapas_relatorio(dess_rel: dict, regen_rel: dict) -> list:
    """Parâmetros das etapas sem as sementes sorteadas para o vídeo."""
    regen = {k: v for k, v in regen_rel.items() if k != "semente"}
    return [
        {"plugin": Dessincronizar.nome, "versao": Dessincronizar.versao, **dess_rel},
        {"plugin": Regeneracao.nome, "versao": Regeneracao.versao, **regen},
    ]


def processar_video(
    entrada,
    destino,
    *,
    forca: float = FORCA_PADRAO,
    max_lado: int = MAX_LADO_PADRAO,
    max_duracao: float = MAX_DURACAO_PADRAO,
    modelo: str | None = None,
    suavizar: bool = False,
    info: dict | None = None,
) -> dict:
    """Grava em ``destino`` (que não pode existir) o vídeo sem marca e sem metadados.

    Retorna o relatório do vídeo. As sementes (transformação geométrica e ruído latente)
    são sorteadas aqui, uma vez por vídeo, e não aparecem no relatório.
    """
    entrada, destino = Path(entrada), Path(destino)
    if destino.exists() or destino.is_symlink():
        raise FileExistsError(f"Destino já existe: {destino.name}")
    if not (isinstance(max_duracao, (int, float)) and 0 < max_duracao < math.inf):
        raise ValueError("A duração máxima precisa ser positiva e finita")
    info = info or info_video(entrada)
    if info["duracao"] is not None and info["duracao"] > max_duracao:
        raise ValueError(
            f"Vídeo de {info['duracao']:.1f} s passa do limite de {max_duracao:g} s "
            "(ajuste com --max-duracao)"
        )
    params_regen = {"forca": float(forca), "max_lado": int(max_lado)}
    if modelo:
        params_regen["modelo"] = modelo
    Regeneracao(**params_regen)  # valida forca, max_lado e modelo antes de abrir o vídeo
    if faltam := Regeneracao.faltantes():
        raise FerramentaAusente(
            "Dependências ausentes: " + ", ".join(faltam) + ". Instale o extra "
            "[difusao] (pip install 'semrastro[difusao]') ou use --rapido."
        )
    tamanho = dimensoes(info["largura"], info["altura"], int(max_lado))
    w, h = tamanho
    dess = Dessincronizar(semente=secrets.randbits(63))
    regen = Regeneracao(**params_regen, semente=secrets.randbits(63))
    fps = info["fps"]
    max_quadros = math.floor(max_duracao * fps) + 1
    estimativa = round(info["duracao"] * fps) if info["duracao"] else max_quadros
    passo_ssim = max(1, math.ceil(estimativa / AMOSTRAS_SSIM))
    tam_quadro = w * h * 3

    destino.parent.mkdir(parents=True, exist_ok=True)
    pasta_tmp = Path(tempfile.mkdtemp(dir=destino.parent, prefix=".semrastro-video-"))
    codificado = pasta_tmp / "codificado.mp4"
    err_dec, err_enc = pasta_tmp / "decodificar.log", pasta_tmp / "codificar.log"
    dec = enc = None
    temporal = _Temporal(suavizar)
    ssims, tempos = [], []
    dess_rel = regen_rel = {}
    quadros = 0
    try:
        with open(err_dec, "wb") as fd, open(err_enc, "wb") as fe:
            dec = subprocess.Popen(
                _cmd_decodificar(entrada, info, tamanho),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=fd,
            )
            enc = subprocess.Popen(
                _cmd_codificar(entrada, info, tamanho, codificado),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=fe,
            )
            inicio_total = perf_counter()
            while dados := dec.stdout.read(tam_quadro):
                if len(dados) != tam_quadro:
                    raise RuntimeError("Quadro incompleto na decodificação")
                quadros += 1
                if quadros > max_quadros:
                    raise ValueError(
                        f"Vídeo passa do limite de {max_duracao:g} s (ajuste com --max-duracao)"
                    )
                inicio = perf_counter()
                quadro = Image.frombytes("RGB", (w, h), dados)
                r_dess = dess.aplicar(quadro)
                r_regen = regen.aplicar(r_dess.imagem)
                dess_rel, regen_rel = r_dess.relatorio, r_regen.relatorio
                ref = np.asarray(r_dess.imagem.convert("RGB"))
                reg = r_regen.imagem.convert("RGB")
                if reg.size != (w, h):
                    reg = reg.resize((w, h), Image.Resampling.LANCZOS)
                out = temporal.passo(ref, np.asarray(reg))
                if (quadros - 1) % passo_ssim == 0:
                    ssims.append(_ssim(ref, out))
                try:
                    enc.stdin.write(out.tobytes())
                except BrokenPipeError:
                    enc.wait()
                    raise RuntimeError(
                        "ffmpeg (codificação) falhou: " + _erro_ffmpeg(err_enc, entrada)
                    ) from None
                tempos.append(perf_counter() - inicio)
            total = perf_counter() - inicio_total
            if dec.wait():
                raise RuntimeError(
                    "ffmpeg (decodificação) falhou: " + _erro_ffmpeg(err_dec, entrada)
                )
            enc.stdin.close()
            if enc.wait():
                raise RuntimeError("ffmpeg (codificação) falhou: " + _erro_ffmpeg(err_enc, entrada))
        if not quadros:
            raise ValueError("Nenhum quadro decodificado")
        metadados = limpar_arquivo(codificado, destino)
    finally:
        _encerrar(dec)
        _encerrar(enc)
        shutil.rmtree(pasta_tmp, ignore_errors=True)
    medidos = tempos[1:] or tempos
    return {
        "ok": bool(metadados["ok"]),
        "tipo_entrada": info["tipo"],
        "quadros": quadros,
        "fps": str(fps),
        "fps_decimal": round(float(fps), 3),
        "duracao_s": round(quadros / float(fps), 3),
        "dimensoes_entrada": [info["largura"], info["altura"]],
        "dimensoes_saida": [w, h],
        "dispositivo": _dispositivo(),
        "segundos_por_quadro": round(sum(medidos) / len(medidos), 4),
        "segundos_primeiro_quadro": round(tempos[0], 4),
        "segundos_total": round(total, 3),
        "ssim": {
            "referencia": "quadro dessincronizado (geometria alinhada), antes da compressão",
            "medio": round(float(np.mean(ssims)), 4),
            "minimo": round(float(np.min(ssims)), 4),
            "amostras": len(ssims),
            "intervalo_quadros": passo_ssim,
        },
        "cintilacao": temporal.relatorio(),
        "etapas": _etapas_relatorio(dess_rel, regen_rel),
        "sementes_registradas": False,
        "codificacao": {"video": "h264 (libx264)", "crf": CRF, "pixels": "yuv420p"},
        "audio": {
            "fluxos": info["audios"],
            "codec": "aac" if info["audios"] else None,
            "marca_de_audio_tratada": False,
        },
        "legendas_descartadas": info["legendas"],
        "metadados": metadados,
    }


# ---------------------------------------------------------------- linha de comando


def planejar(entrada: Path, saida: Path):
    """Lista (origem, destino relativo, info) dos vídeos e os itens ignorados."""
    if entrada.is_symlink() or saida.is_symlink():
        raise ValueError("Use caminhos reais, sem links simbólicos")
    entrada = entrada.resolve(strict=True)
    saida = saida.resolve()
    if entrada.is_relative_to(saida) or saida.is_relative_to(entrada):
        raise ValueError("Entrada e saída devem ser separadas (a saída não pode ficar dentro)")
    if saida.exists() and (not saida.is_dir() or any(saida.iterdir())):
        raise ValueError("Use uma pasta de saída nova ou vazia")
    pasta = entrada.is_dir()
    base = entrada if pasta else entrada.parent
    itens = sorted(entrada.rglob("*")) if pasta else [entrada]
    lote, ignorados, destinos = [], [], set()
    for f in itens:
        rel = f.relative_to(base)
        if f.is_symlink() or not f.is_file():
            if f.is_symlink():
                ignorados.append(str(rel))
            continue
        try:
            tipo = detectar_tipo(f)
            info = info_video(f, tipo) if tipo and TIPOS[tipo][0] == "midia" else None
        except (OSError, ValueError) as exc:
            if not pasta:
                raise ValueError(f"Não foi possível usar o vídeo: {exc}") from None
            info = None
        if info is None:
            if not pasta:
                raise ValueError("Formato não suportado: use um arquivo de vídeo")
            ignorados.append(str(rel))
            continue
        nome = rel.with_suffix(EXTENSAO)
        if nome.parts[0] == RELATORIO or nome in destinos:
            raise ValueError(f"Destino ambíguo: {nome}")
        destinos.add(nome)
        lote.append((f, rel, nome, info))
    return saida, lote, ignorados


def _imprimivel(texto) -> str:
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in str(texto)
    )


def _linha(rel, destino, r) -> str:
    parado = r["cintilacao"].get("areas_paradas", {})
    excesso = f" | cintilação extra {parado['excesso']:+.2f}" if "excesso" in parado else ""
    meta = "metadados limpos" if r["metadados"]["ok"] else "RESTARAM metadados"
    return (
        f"{'OK' if r['ok'] else 'RESTOU':6} {_imprimivel(rel)} -> {_imprimivel(destino)} | "
        f"{r['quadros']} quadros a {r['fps_decimal']:g} fps | "
        f"{r['segundos_por_quadro']:.2f} s/quadro | SSIM {r['ssim']['medio']:.3f}"
        f"{excesso} | {meta}"
    )


def _sem_caminhos_absolutos(msg: str, *pares) -> str:
    for absoluto, curto in pares:
        msg = msg.replace(str(absoluto), str(curto))
    return msg


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="semrastro-video",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("entrada", type=Path, help="Arquivo ou pasta")
    ap.add_argument("saida", type=Path, help="Pasta nova ou vazia")
    ap.add_argument(
        "--rapido",
        action="store_true",
        help="Só limpa metadados e C2PA (o mesmo que semrastro-meta), sem tocar nos pixels",
    )
    ap.add_argument(
        "--forca",
        type=float,
        default=FORCA_PADRAO,
        help=f"Força da regeneração, de 0,01 a 1 (padrão {FORCA_PADRAO})",
    )
    ap.add_argument(
        "--max-lado",
        type=int,
        default=MAX_LADO_PADRAO,
        help=f"Lado maior do processamento e da saída, em pixels (padrão {MAX_LADO_PADRAO})",
    )
    ap.add_argument(
        "--max-duracao",
        type=float,
        default=MAX_DURACAO_PADRAO,
        help=f"Recusa vídeos mais longos, em segundos (padrão {MAX_DURACAO_PADRAO:g})",
    )
    ap.add_argument("--modelo", help="Identificador com revisão cadastrada no servidor")
    ap.add_argument(
        "--nomes-neutros",
        action="store_true",
        help="Todas as saídas viram video-0001.mp4, sem os nomes e as pastas originais",
    )
    ap.add_argument(
        "--suavizar",
        action="store_true",
        help="Suaviza o resíduo no tempo: menos cintilação em áreas paradas, mas a marca "
        "volta a ser lida com mais facilidade (medido com Video Seal)",
    )
    args = ap.parse_args(argv)
    if args.rapido:
        neutros = ["--nomes-neutros"] if args.nomes_neutros else []
        return limpar_metadados([*neutros, "--", str(args.entrada), str(args.saida)])
    try:
        Regeneracao(
            forca=args.forca,
            max_lado=args.max_lado,
            **({"modelo": args.modelo} if args.modelo else {}),
        )
        if not (0 < args.max_duracao < math.inf):
            raise ValueError("--max-duracao precisa ser positiva e finita")
        if faltam := Regeneracao.faltantes():
            raise FerramentaAusente(
                "Dependências ausentes: " + ", ".join(faltam) + ". Instale o extra "
                "[difusao] (pip install 'semrastro[difusao]') ou use --rapido."
            )
        saida, lote, ignorados = planejar(args.entrada, args.saida)
        saida.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError, FerramentaAusente) as exc:
        print(f"Erro: {_imprimivel(exc)}", file=sys.stderr)
        return 2
    if lote and _dispositivo() == "cpu":
        print(
            "Aviso: sem GPU CUDA. A regeneração roda na CPU e fica muito lenta "
            "(segundos por quadro); para testar, use --max-lado menor.",
            file=sys.stderr,
        )
    arquivos, falhas = {}, 0
    nomes = nomear([nome for _, _, nome, _ in lote], "video", args.nomes_neutros)
    for (origem, rel, _, info), nome in zip(lote, nomes, strict=True):
        try:
            r = processar_video(
                origem,
                saida / nome,
                forca=args.forca,
                max_lado=args.max_lado,
                max_duracao=args.max_duracao,
                modelo=args.modelo,
                suavizar=args.suavizar,
                info=info,
            )
        except Exception as exc:  # noqa: BLE001 - um vídeo ruim não interrompe o lote
            falhas += 1
            msg = _sem_caminhos_absolutos(
                str(exc), (origem, rel), (saida / nome, nome), (saida, "SAIDA")
            )
            arquivos[str(rel)] = {"ok": False, "erro": f"{type(exc).__name__}: {msg}"}
            print(f"ERRO   {_imprimivel(rel)}: {_imprimivel(msg)}")
            continue
        arquivos[str(rel)] = {"saida": str(nome), **r}
        falhas += not r["ok"]
        print(_linha(rel, nome, r))
    for rel in ignorados:
        print(f"IGNORADO {_imprimivel(rel)}")
    resumo = {
        "total": len(lote),
        "ok": sum(1 for r in arquivos.values() if r.get("ok")),
        "erros": sum(1 for r in arquivos.values() if "erro" in r),
        "ignorados": len(ignorados),
    }
    parametros = {
        "forca": args.forca,
        "max_lado": args.max_lado,
        "max_duracao_s": args.max_duracao,
        "modelo": args.modelo or Regeneracao.parametros["modelo"],
        "suavizacao": args.suavizar,
    }
    publicar_json(
        saida / RELATORIO,
        {"resumo": resumo, "parametros": parametros, "arquivos": arquivos, "ignorados": ignorados},
    )
    print(f"{resumo['ok']}/{resumo['total']} vídeos processados; relatório em {saida / RELATORIO}")
    if not lote:
        print("Nenhum vídeo compatível", file=sys.stderr)
        return 2
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
