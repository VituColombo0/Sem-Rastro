"""Medições independentes de estrutura, pixels e classificadores opcionais."""

import io
import zlib
from importlib.metadata import PackageNotFoundError, version

import c2pa
import numpy as np
from PIL import Image
from skimage.metrics import peak_signal_noise_ratio, structural_similarity

from ..imagens import MAX_LADO, MAX_PIXELS

REV_CLASSIF = "c7e223baf11bc40528af364ba7bdea030ef42f9e"


def metadados(img):
    info = set(img.info)
    exif = bool(img.getexif())
    return {"tem_metadados": bool(info or exif), "chaves": sorted(info), "exif": exif}


def qualidade(orig, nova):
    if orig.size != nova.size:
        raise ValueError("As dimensões da referência e da saída divergem")
    if orig.mode != nova.mode:
        if "I;16" in (orig.mode, nova.mode):
            raise ValueError("Perda de profundidade")
        modo = "RGBA" if any("A" in x.getbands() for x in (orig, nova)) else "RGB"
        orig, nova = orig.convert(modo), nova.convert(modo)
    a, b = np.asarray(orig), np.asarray(nova)
    iguais = np.array_equal(a, b)
    faixa = int(np.iinfo(a.dtype).max)
    res = {"pixels_identicos": iguais, "psnr": None, "ssim": None}
    if not iguais:
        res["psnr"] = round(float(peak_signal_noise_ratio(a, b, data_range=faixa)), 2)
    lado = min(orig.size)
    if lado < 3:
        res["motivo_ssim"] = "lado menor que 3"
    elif iguais:
        res["ssim"] = 1.0
    else:
        janela = min(7, lado if lado % 2 else lado - 1)
        valor = structural_similarity(
            a, b, channel_axis=2 if a.ndim == 3 else None, win_size=janela, data_range=faixa
        )
        res["ssim"] = float(valor)
    return res


def c2pa_bytes(dados: bytes, mime: str = "image/jpeg") -> dict:
    """Presença de manifesto não equivale a autenticação da assinatura."""
    try:
        with c2pa.Reader(mime, io.BytesIO(dados)):
            return {"c2pa": True, "estado": "detectado"}
    except c2pa.C2paError.ManifestNotFound:
        return {"c2pa": False, "estado": "nao_detectado"}
    except (c2pa.C2paError.Manifest, c2pa.C2paError.Decoding, c2pa.C2paError.Verify) as exc:
        return {"c2pa": None, "estado": "invalido", "motivo": type(exc).__name__}
    except (c2pa.C2paError, OSError, ValueError, RuntimeError) as exc:
        return {"c2pa": None, "estado": "erro", "motivo": type(exc).__name__}


def _tamanho_png(cabecalho):
    """Tamanho descomprimido com um byte de filtro por linha, sem entrelaçamento."""
    largura = int.from_bytes(cabecalho[:4], "big")
    altura = int.from_bytes(cabecalho[4:8], "big")
    bits, tipo, compressao, filtro, entrelacado = cabecalho[8:]
    canais = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(tipo)
    if (
        min(largura, altura) < 1
        or max(largura, altura) > MAX_LADO
        or largura * altura > MAX_PIXELS
        or not canais
        or bits not in (1, 2, 4, 8, 16)
        or (tipo not in (0, 3) and bits < 8)
        or (tipo == 3 and bits == 16)
        or compressao
        or filtro
        or entrelacado
    ):
        raise ValueError("Cabeçalho fora do contrato do PNG de saída")
    return altura * (1 + (largura * canais * bits + 7) // 8)


def _consumir_idat(fluxo, dados, restante):
    # O Pillow pode concluir a imagem ao receber a última linha, antes do
    # fim de zlib. Verifique o fluxo completo sem materializar outra foto.
    while dados:
        parte = fluxo.decompress(dados, min(restante + 1, 65536))
        restante -= len(parte)
        if restante < 0 or fluxo.unused_data:
            raise ValueError("Dados excedentes no IDAT")
        dados = fluxo.unconsumed_tail
    return restante


def _blocos(dados):
    if not dados.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Assinatura PNG inválida")
    offset = 8
    tipos = set()
    fluxo = zlib.decompressobj()
    restante = 0
    anterior = None
    while offset + 12 <= len(dados):
        n = int.from_bytes(dados[offset : offset + 4], "big")
        fim = offset + 8 + n
        if fim + 4 > len(dados):
            raise ValueError("Bloco incompleto")
        bloco = dados[offset + 4 : offset + 8].decode("ascii")
        if zlib.crc32(memoryview(dados)[offset + 4 : fim]) != int.from_bytes(
            dados[fim : fim + 4], "big"
        ):
            raise ValueError("CRC inválido")
        if (not tipos and bloco != "IHDR") or (bloco == "IHDR" and (tipos or n != 13)):
            raise ValueError("Cabeçalho inválido")
        if bloco == "IHDR":
            restante = _tamanho_png(dados[offset + 8 : fim])
        elif bloco == "IDAT":
            if "IDAT" in tipos and anterior != "IDAT":
                raise ValueError("Blocos IDAT separados")
            restante = _consumir_idat(fluxo, memoryview(dados)[offset + 8 : fim], restante)
        anterior = bloco
        tipos.add(bloco)
        offset = fim + 4
        if bloco == "IEND":
            if n or offset != len(dados) or restante or not fluxo.eof:
                raise ValueError("Fim de PNG inválido")
            return tipos
    raise ValueError("PNG truncado")


def verificar_arquivo(dados: bytes) -> dict:
    """Verifica o contrato de saída PNG estática, sem blocos auxiliares."""
    try:
        blocos = _blocos(dados)
        with Image.open(io.BytesIO(dados), formats=["PNG"]) as img:
            img.load()
            tem_exif = bool(img.getexif())
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, zlib.error) as exc:
        return {
            "limpo": False,
            "estado": "invalido",
            "achados": ["png_invalido"],
            "motivo": type(exc).__name__,
            "c2pa": {"estado": "nao_executado"},
        }
    achados = blocos - {"IHDR", "IDAT", "IEND"}
    if tem_exif:
        achados.add("eXIf")
    manifesto = c2pa_bytes(dados, "image/png")
    if manifesto["c2pa"]:
        achados.add("c2pa")
    estado = "detectado" if achados else manifesto["estado"]
    return {
        "limpo": estado == "nao_detectado",
        "estado": estado,
        "achados": sorted(achados),
        "c2pa": manifesto,
        "escopo": "estrutura_png",
    }


def medir_trustmark(img):
    try:
        versao = version("trustmark")
    except PackageNotFoundError:
        versao = None
    registro = {"detector": "TrustMark", "versao": versao, "modelo": "Q"}
    try:
        resultado = trustmark(img)
        sinal = resultado["trustmark"]
        if not isinstance(sinal, bool):
            raise ValueError("Leitura do detector inválida")
        return {
            **registro,
            "estado": "detectado" if sinal else "nao_detectado",
            "leituras": resultado.get("leituras", {}),
        }
    except ImportError:
        return {**registro, "estado": "nao_executado", "motivo": "dependencia_indisponivel"}
    except Exception as exc:
        # Fronteira externa: uma falha de modelo não é um resultado negativo.
        return {**registro, "estado": "erro", "motivo": type(exc).__name__}


MARCA_TESTE = "SEMRASTRO"  # 9 bytes = 72 bits


def inserir_marca_dwt(img: Image.Image, texto: str = MARCA_TESTE) -> Image.Image:
    """Insere marca invisível DWT-DCT-SVD (a mesma família usada pelo Stable Diffusion). Só para a bateria."""
    import cv2
    from imwatermark import WatermarkEncoder

    enc = WatermarkEncoder()
    enc.set_watermark("bytes", texto.encode())
    bgr = enc.encode(cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR), "dwtDctSvd")
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def marca_dwt(img: Image.Image, texto: str = MARCA_TESTE) -> dict:
    """Porcentagem de bits da marca recuperados para o texto conhecido neste ensaio."""
    import cv2
    from imwatermark import WatermarkDecoder

    dec = WatermarkDecoder("bytes", len(texto.encode()) * 8)
    lido = dec.decode(cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR), "dwtDctSvd")
    esp = np.unpackbits(np.frombuffer(texto.encode(), np.uint8))
    got = np.unpackbits(np.frombuffer(bytes(lido), np.uint8))
    if not len(esp) or len(got) != len(esp):
        raise ValueError("Leitura DWT incompleta ou incompatível")
    acerto = float((esp == got).mean() * 100)
    return {
        "bits_ok_pct": round(acerto, 4),
        "marca_presente": acerto >= 85,
        "invertida": acerto <= 15,
    }


_CLASSIF = {}


def parece_ia(img: Image.Image, modelo: str = "umm-maybe/AI-image-detector") -> dict:
    """Probabilidade de 'imagem gerada por IA' segundo um classificador aberto (precisa do extra [difusao])."""
    from transformers import pipeline

    if modelo not in _CLASSIF:
        import torch

        _CLASSIF[modelo] = pipeline(
            "image-classification",
            model=modelo,
            revision=REV_CLASSIF,
            device=0 if torch.cuda.is_available() else -1,
        )
    saida = _CLASSIF[modelo](img.convert("RGB"))
    p = next(
        (s["score"] for s in saida if s["label"].lower() in ("artificial", "fake", "ai")), None
    )
    return {"prob_ia": float(p) if p is not None else None}


_TM = {}


def modelo_trustmark(dispositivo=None):
    """Carrega o leitor Q sob demanda. O pipeline nunca carrega o removedor."""
    from trustmark import TrustMark

    if dispositivo not in _TM:
        opcoes = {"device": dispositivo} if dispositivo else {}
        _TM[dispositivo] = TrustMark(verbose=False, model_type="Q", loadRemover=False, **opcoes)
    return _TM[dispositivo]


def _presenca(modelo, rgb):
    _, presente, _ = modelo.decode(rgb)
    if not isinstance(presente, (bool, np.bool_)):
        raise ValueError("Detector não retornou uma leitura")
    return bool(presente)


def trustmark(img: Image.Image) -> dict:
    """Um positivo em qualquer leitor disponível sinaliza o PNG."""
    modelo = modelo_trustmark()
    rgb = img.convert("RGB")
    dispositivo = str(modelo.device)
    leituras = {dispositivo: _presenca(modelo, rgb)}
    if dispositivo != "cpu":
        leituras["cpu"] = _presenca(modelo_trustmark("cpu"), rgb)
    return {"trustmark": any(leituras.values()), "leituras": leituras}


def inserir_trustmark(img: Image.Image, texto: str = "semrastro") -> Image.Image:
    return modelo_trustmark().encode(img.convert("RGB"), texto)


def medir_dwt(img):
    registro = {"detector": "DWT-DCT-SVD", "texto": MARCA_TESTE, "limiar_pct": 85}
    if img.width * img.height < 256 * 256 or min(img.size) < 8:
        return {**registro, "estado": "nao_aplicavel", "motivo": "dimensoes_insuficientes"}
    try:
        registro["versao"] = version("invisible-watermark")
        leitura = marca_dwt(img)
        if not isinstance(leitura["marca_presente"], bool):
            raise ValueError("Leitura DWT inválida")
        invertida = leitura.get("invertida", False)
        return {
            **registro,
            "bits_ok_pct": leitura["bits_ok_pct"],
            "invertida": invertida,
            "estado": "detectado" if leitura["marca_presente"] or invertida else "nao_detectado",
        }
    except ImportError:
        return {**registro, "estado": "nao_executado", "motivo": "dependencia_indisponivel"}
    except Exception as exc:
        return {**registro, "estado": "erro", "motivo": type(exc).__name__}


def inconclusivo(*leituras):
    return any(r["estado"] in {"nao_executado", "erro"} for r in leituras)
