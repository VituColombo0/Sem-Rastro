"""Medições independentes de estrutura, pixels e classificadores opcionais."""

import html
import io
import json
import re
import zlib
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version

import c2pa
import numpy as np
from PIL import Image
from skimage.metrics import peak_signal_noise_ratio, structural_similarity

from ..imagens import FORMATOS, MAX_LADO, MAX_PIXELS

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


# Nunca buscar manifesto remoto nem OCSP: um arquivo enviado não pode fazer o servidor acessar a rede.
_C2PA_LOCAL = {"verify": {"remote_manifest_fetch": False, "ocsp_fetch": False}}


@contextmanager
def leitor_c2pa_local(mime: str, fluxo):
    """Leitor C2PA que só usa o que está no arquivo: sem manifesto remoto e sem OCSP.

    Não há volta para a leitura padrão do c2pa, que busca a URL de manifesto remoto
    apontada pelo próprio arquivo (o arquivo é de terceiros; a busca seria SSRF).
    Use em todo lugar que abrir c2pa.Reader com bytes recebidos.
    """
    with c2pa.Context(c2pa.Settings.from_dict(_C2PA_LOCAL)) as contexto:
        with c2pa.Reader(mime, fluxo, context=contexto) as leitor:
            yield leitor


def _leitor_c2pa(mime: str, dados: bytes):
    return leitor_c2pa_local(mime, io.BytesIO(dados))


def _ler_c2pa(dados: bytes, mime: str) -> tuple[dict, dict | None]:
    """Resumo no formato de c2pa_bytes e, quando houver, o JSON do armazém de manifestos."""
    try:
        with _leitor_c2pa(mime, dados) as leitor:
            try:
                armazem = json.loads(leitor.json())
            except Exception:
                # O manifesto existe; só a leitura detalhada falhou.
                armazem = None
            return {"c2pa": True, "estado": "detectado"}, armazem
    except c2pa.C2paError.ManifestNotFound:
        return {"c2pa": False, "estado": "nao_detectado"}, None
    except (c2pa.C2paError.Manifest, c2pa.C2paError.Decoding, c2pa.C2paError.Verify) as exc:
        return {"c2pa": None, "estado": "invalido", "motivo": type(exc).__name__}, None
    except (c2pa.C2paError, OSError, ValueError, RuntimeError) as exc:
        return {"c2pa": None, "estado": "erro", "motivo": type(exc).__name__}, None


def c2pa_bytes(dados: bytes, mime: str = "image/jpeg") -> dict:
    """Presença de manifesto não equivale a autenticação da assinatura."""
    return _ler_c2pa(dados, mime)[0]


# Proveniência do arquivo original ------------------------------------------------

_ALIAS_MIME = {
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
    "image/x-png": "image/png",
    "image/x-webp": "image/webp",
    "image/tif": "image/tiff",
    "image/x-tiff": "image/tiff",
    "image/heic-sequence": "image/heic",
    "image/heif-sequence": "image/heif",
}
_MIMES_C2PA = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/tiff",
        "image/heic",
        "image/heif",
        "image/avif",
        "image/gif",
    }
)
_MARCAS_HEIC = frozenset({b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"hevm", b"hevs"})
_MARCAS_HEIF = frozenset({b"mif1", b"msf1", b"mif2"})

# Último segmento dos termos IPTC (cv.iptc.org/newscodes/digitalsourcetype/).
TIPOS_IA = frozenset(
    {
        "trainedAlgorithmicMedia",
        "compositeWithTrainedAlgorithmicMedia",
        "algorithmicallyEnhanced",
        "algorithmicMedia",
        "compositeSynthetic",
    }
)
TIPOS_NAO_IA = frozenset(
    {
        "digitalCapture",
        "computationalCapture",
        "negativeFilm",
        "positiveFilm",
        "print",
        "humanEdits",
        "minorHumanEdits",
        "compositeCapture",
        "digitalCreation",
        "digitalArt",
        "dataDrivenMedia",
        "screenCapture",
        "virtualRecording",
        "composite",
    }
)

# Chaves de texto PNG que, na prática, carregam um bloco de metadados conhecido.
_TEXTO_PNG = {
    "xml:com.adobe.xmp": "xmp",
    "raw profile type exif": "exif",
    "raw profile type app1": "exif",
    "raw profile type iptc": "iptc",
    "raw profile type 8bim": "iptc",
    "raw profile type xmp": "xmp",
    "raw profile type icc": "icc",
    "raw profile type icm": "icc",
}
_RE_TIPO_XMP = re.compile(rb"digitalsourcetype/([A-Za-z]{1,80})", re.IGNORECASE)
_RE_CREATOR = re.compile(rb"CreatorTool\s*(?:=\s*[\"']([^\"'<]*)[\"']|>([^<]*)<)")
_TAGS_TIFF = frozenset({270, 271, 272, 305, 306, 315, 33432, 34665, 34853})
_MAX_BLOCOS = 4096
_MAX_TEXTO = 200
# Total descomprimido por arquivo, somando todos os blocos de texto PNG.
_ORCAMENTO_ZLIB = 8 * 1024**2


def detectar_mime(dados: bytes) -> str | None:
    """Tipo de imagem pela assinatura do conteúdo, sem confiar na extensão."""
    if dados.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if dados.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    if dados[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if dados[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if dados[4:8] == b"ftyp":
        fim = min(len(dados), int.from_bytes(dados[:4], "big"), 256)
        marcas = {dados[8:12]} | {dados[i : i + 4] for i in range(16, fim - 3, 4)}
        if marcas & {b"avif", b"avis"}:
            return "image/avif"
        if marcas & _MARCAS_HEIC:
            return "image/heic"
        if marcas & _MARCAS_HEIF:
            return "image/heif"
    return None


def _texto(valor) -> str | None:
    """Texto curto e imprimível, ou None."""
    if isinstance(valor, (bytes, bytearray)):
        valor = bytes(valor).decode("utf-8", "replace")
    if not isinstance(valor, str):
        return None
    limpo = "".join(c for c in valor if c.isprintable()).strip()
    return limpo[:_MAX_TEXTO] or None


def _inflar(dados: bytes, achados: dict) -> bytes | None:
    """Descomprime gastando do orçamento do arquivo; bloco que estoura devolve None."""
    limite = achados["orcamento"]
    if limite <= 0:
        return None
    try:
        fluxo = zlib.decompressobj()
        saida = fluxo.decompress(dados, limite)
    except zlib.error:
        return None
    # Conta o que foi descomprimido mesmo quando o bloco é descartado: muitos blocos
    # pequenos que inflam para megabytes não podem somar gigabytes na memória.
    achados["orcamento"] -= len(saida)
    return None if fluxo.unconsumed_tail else saida


def _blocos_png(dados: bytes, achados: dict) -> None:
    offset = 8
    for _ in range(_MAX_BLOCOS):
        if offset + 8 > len(dados):
            return
        n = int.from_bytes(dados[offset : offset + 4], "big")
        tipo = dados[offset + 4 : offset + 8]
        corpo = dados[offset + 8 : offset + 8 + n]
        offset += 12 + n
        if tipo in (b"tEXt", b"zTXt", b"iTXt"):
            chave_b, _, resto = corpo.partition(b"\x00")
            chave = _texto(chave_b.decode("latin-1"))
            if not chave:
                continue
            nome = _TEXTO_PNG.get(chave.lower(), chave)
            achados["nomes"].add(nome)
            if nome != "xmp" and chave.lower() != "software":
                continue  # o conteúdo dos demais blocos de texto não é usado
            valor = None
            if tipo == b"tEXt":
                valor = resto
            elif tipo == b"zTXt" and resto[:1] == b"\x00":
                valor = _inflar(resto[1:], achados)
            elif tipo == b"iTXt" and len(resto) >= 2:
                partes = resto[2:].split(b"\x00", 2)
                if len(partes) == 3:
                    valor = _inflar(partes[2], achados) if resto[0] else partes[2]
            if valor is None:
                continue
            if nome == "xmp":
                achados["xmp"].append(valor)
            elif chave.lower() == "software":
                achados.setdefault("software_texto", valor)
        elif tipo == b"eXIf":
            achados["nomes"].add("exif")
            achados["exif"].append(corpo)
        elif tipo == b"iCCP":
            achados["nomes"].add("icc")
        elif tipo == b"caBX":
            achados["nomes"].add("c2pa")
        elif tipo == b"IEND":
            return


def _blocos_jpeg(dados: bytes, achados: dict) -> None:
    offset = 2
    for _ in range(_MAX_BLOCOS):
        if offset >= len(dados) or dados[offset] != 0xFF:
            return
        while offset < len(dados) and dados[offset] == 0xFF:
            offset += 1  # bytes de preenchimento
        if offset >= len(dados):
            return
        marcador = dados[offset]
        offset += 1
        if marcador in (0x01, 0xD8) or 0xD0 <= marcador <= 0xD7:
            continue
        if marcador in (0xD9, 0xDA):
            return  # metadados ficam antes da varredura de pixels
        n = int.from_bytes(dados[offset : offset + 2], "big")
        if n < 2:
            return
        corpo = dados[offset + 2 : offset + n]
        offset += n
        if marcador == 0xE1 and corpo.startswith(b"Exif\x00\x00"):
            achados["nomes"].add("exif")
            achados["exif"].append(corpo)
        elif marcador == 0xE1 and corpo.startswith(b"http://ns.adobe.com/xap/1.0/\x00"):
            achados["nomes"].add("xmp")
            achados["xmp"].append(corpo[29:])
        elif marcador == 0xE1 and corpo.startswith(b"http://ns.adobe.com/xmp/extension/\x00"):
            achados["nomes"].add("xmp")
            achados["xmp"].append(corpo[35:])
        elif marcador == 0xED and corpo.startswith(b"Photoshop 3.0\x00"):
            achados["nomes"].add("iptc" if b"8BIM\x04\x04" in corpo else "photoshop")
        elif marcador == 0xE2 and corpo.startswith(b"ICC_PROFILE\x00"):
            achados["nomes"].add("icc")
        elif marcador == 0xEB and corpo.startswith(b"JP") and b"c2pa" in corpo:
            achados["nomes"].add("c2pa")
        elif marcador == 0xFE:
            achados["nomes"].add("comentario")


def _blocos_webp(dados: bytes, achados: dict) -> None:
    offset = 12
    for _ in range(_MAX_BLOCOS):
        if offset + 8 > len(dados):
            return
        tipo = dados[offset : offset + 4]
        n = int.from_bytes(dados[offset + 4 : offset + 8], "little")
        corpo = dados[offset + 8 : offset + 8 + n]
        offset += 8 + n + (n & 1)
        if tipo == b"EXIF":
            achados["nomes"].add("exif")
            achados["exif"].append(corpo)
        elif tipo == b"XMP ":
            achados["nomes"].add("xmp")
            achados["xmp"].append(corpo)
        elif tipo == b"ICCP":
            achados["nomes"].add("icc")
        elif tipo == b"C2PA":
            achados["nomes"].add("c2pa")


def _blocos_pil(dados: bytes, achados: dict) -> None:
    """HEIC, TIFF e demais formatos: só cabeçalhos, sem decodificar pixels."""
    # Mesmos formatos aceitos pela API e pela CLI: bytes enviados não passam por
    # todos os decodificadores do Pillow.
    with Image.open(io.BytesIO(dados), formats=FORMATOS) as img:
        info = img.info
        if info.get("exif"):
            achados["nomes"].add("exif")
            achados["exif"].append(info["exif"])
        if info.get("icc_profile"):
            achados["nomes"].add("icc")
        for chave in ("xmp", "XML:com.adobe.xmp"):
            if valor := info.get(chave):
                achados["nomes"].add("xmp")
                achados["xmp"].append(valor.encode() if isinstance(valor, str) else bytes(valor))
        if isinstance(comentario := info.get("comment"), (bytes, str)) and comentario:
            achados["nomes"].add("comentario")
        tags = getattr(img, "tag_v2", None)
        if tags is not None:
            if tags.get(700):
                achados["nomes"].add("xmp")
                valor = tags[700]
                achados["xmp"].append(valor.encode() if isinstance(valor, str) else bytes(valor))
            if tags.get(33723) is not None:
                achados["nomes"].add("iptc")
            if tags.get(34675) is not None:
                achados["nomes"].add("icc")
            if _TAGS_TIFF & set(tags):
                achados["nomes"].add("exif")
            if tags.get(305):
                achados.setdefault("software_texto", tags[305])


def _software_exif(blocos: list) -> str | None:
    for bruto in blocos:
        try:
            exif = Image.Exif()
            exif.load(bytes(bruto))
            if valor := _texto(exif.get(305)):
                return valor
        except Exception:
            continue
    return None


def _tipos_em(objeto, saida: list) -> None:
    """Todos os valores de digitalSourceType, na ordem em que aparecem."""
    if isinstance(objeto, dict):
        for chave, valor in objeto.items():
            if chave == "digitalSourceType" and isinstance(valor, str):
                saida.append(valor)
            else:
                _tipos_em(valor, saida)
    elif isinstance(objeto, list):
        for item in objeto:
            _tipos_em(item, saida)


def _segmento(valor: str) -> str | None:
    final = valor.strip().rstrip("/").rsplit("/", 1)[-1].rsplit("#", 1)[-1]
    return final if re.fullmatch(r"[A-Za-z]{1,80}", final) else None


def _escolher_tipo(valores) -> str | None:
    """O primeiro tipo que indica IA; sem ele, o primeiro declarado."""
    tipos = [t for t in map(_segmento, valores) if t]
    return next((t for t in tipos if t in TIPOS_IA), tipos[0] if tipos else None)


def _resumo_manifesto(armazem) -> dict:
    vazio = {"assinante": None, "gerador": None, "tipo_fonte": None}
    if not isinstance(armazem, dict) or not isinstance(armazem.get("manifests"), dict):
        return vazio
    manifestos = armazem["manifests"]
    rotulo_ativo = armazem.get("active_manifest")
    ativo = manifestos.get(rotulo_ativo) if isinstance(rotulo_ativo, str) else None
    if not isinstance(ativo, dict):
        return vazio
    assinatura = ativo.get("signature_info")
    assinante = _texto(assinatura.get("issuer")) if isinstance(assinatura, dict) else None
    gerador = _texto(ativo.get("claim_generator"))
    if not gerador:
        info = ativo.get("claim_generator_info")
        info = [info] if isinstance(info, dict) else info if isinstance(info, list) else []
        nomes = [n for n in (_texto(i.get("name")) for i in info if isinstance(i, dict)) if n]
        gerador = _texto(", ".join(nomes)) if nomes else None
    # Primeiro o manifesto ativo; ingredientes só quando ele não declara a origem.
    valores = []
    _tipos_em(ativo.get("assertions"), valores)
    if not valores:
        for rotulo, outro in manifestos.items():
            if rotulo != rotulo_ativo and isinstance(outro, dict):
                _tipos_em(outro.get("assertions"), valores)
    return {"assinante": assinante, "gerador": gerador, "tipo_fonte": _escolher_tipo(valores)}


def _gerado_por_ia(tipo: str | None) -> bool | None:
    if tipo in TIPOS_IA:
        return True
    if tipo in TIPOS_NAO_IA:
        return False
    return None


def proveniencia(dados: bytes, mime: str | None = None) -> dict:
    """Lê do arquivo original quem assinou, qual programa gerou e que metadados ele traz.

    "c2pa" e "estado" seguem c2pa_bytes: presença de manifesto não autentica a
    assinatura. "metadados" lista os blocos encontrados (exif, xmp, iptc, icc,
    chaves de texto PNG como "parameters", c2pa). Nunca lança exceção: arquivo
    ilegível devolve estado "erro".
    """
    resultado = {
        "c2pa": None,
        "estado": "erro",
        "assinante": None,
        "gerador": None,
        "tipo_fonte": None,
        "gerado_por_ia": None,
        "metadados": [],
        "software": None,
    }
    try:
        dados = bytes(dados)
        detectado = detectar_mime(dados)
        pedido = mime.split(";")[0].strip().lower() if isinstance(mime, str) else ""
        pedido = _ALIAS_MIME.get(pedido, pedido)
        escolhido = pedido if pedido in _MIMES_C2PA else detectado
        if escolhido:
            leitura, armazem = _ler_c2pa(dados, escolhido)
            resultado["c2pa"], resultado["estado"] = leitura["c2pa"], leitura["estado"]
            resultado.update(_resumo_manifesto(armazem))

        achados = {"nomes": set(), "exif": [], "xmp": [], "orcamento": _ORCAMENTO_ZLIB}
        legivel = True
        try:
            if detectado == "image/png":
                _blocos_png(dados, achados)
            elif detectado == "image/jpeg":
                _blocos_jpeg(dados, achados)
            elif detectado == "image/webp":
                _blocos_webp(dados, achados)
            else:
                _blocos_pil(dados, achados)
        except Exception:
            # Metadados ilegíveis não apagam o que o C2PA já revelou.
            legivel = False
        if not escolhido:
            if not legivel:
                return resultado
            # Formato sem leitor C2PA (BMP, por exemplo), mas legível.
            resultado["c2pa"], resultado["estado"] = False, "nao_detectado"
        if resultado["estado"] in ("detectado", "invalido"):
            achados["nomes"].add("c2pa")
        resultado["metadados"] = sorted(achados["nomes"])

        xmp = b"\n".join(achados["xmp"])
        if resultado["tipo_fonte"] is None and xmp:
            resultado["tipo_fonte"] = _escolher_tipo(
                m.decode("ascii") for m in _RE_TIPO_XMP.findall(xmp)
            )
        resultado["gerado_por_ia"] = _gerado_por_ia(resultado["tipo_fonte"])

        software = _software_exif(achados["exif"]) or _texto(achados.get("software_texto"))
        if not software and xmp and (achado := _RE_CREATOR.search(xmp)):
            software = _texto(html.unescape((achado[1] or achado[2]).decode("utf-8", "replace")))
        resultado["software"] = software
    except Exception:
        # Fronteira externa: o relatório de origem nunca derruba o processamento.
        resultado["estado"] = "erro"
    return resultado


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
