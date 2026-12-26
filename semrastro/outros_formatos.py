"""Limpeza de metadados e proveniência (C2PA) em vídeo, áudio, PDF e documentos Office.

Só trata metadados, manifestos C2PA e rótulos de origem. Não tenta remover marcas
d'água embutidas no sinal de vídeo ou áudio.

- Vídeo e áudio: remux com ffmpeg sem recodificar (``-c copy``), descartando metadados
  globais e por fluxo, capítulos, fluxos de dados, anexos, capas e faixas de legenda
  (drones e câmeras de ação gravam GPS e dados da câmera nelas). O ffmpeg não copia
  caixas desconhecidas (``uuid`` C2PA, XMP), então o manifesto some no remux. Também
  remove as unidades SEI de H.264/HEVC (texto do codificador), inclusive as que o
  HEVC guarda na caixa ``hvcC``, e as etiquetas APEv2, ID3v1 e Lyrics3 do fim do MP3.
- PDF: reescrito com pypdf sem dicionário Info, sem XMP, sem PieceInfo, sem o arquivo
  associado C2PA, sem autor e data das anotações, sem ``/LastModified`` e sem
  JavaScript; os JPEG embutidos perdem EXIF, XMP, IPTC e C2PA sem recompressão.
- DOCX/XLSX/PPTX: o zip é reescrito zerando ``docProps/core.xml`` e ``app.xml``,
  removendo ``custom.xml``, a miniatura, o manifesto C2PA (``META-INF/*.c2pa``),
  comentários e seus autores, ``customXml``, o modelo anexado com caminho local e o
  ``absPath`` do Excel. Revisões controladas são aceitas (inserções ficam, exclusões
  somem) e os identificadores de sessão (``rsid``) saem. As imagens internas passam pela
  mesma limpeza de metadados das fotos, e vídeo e áudio internos pelo remux acima.

Cada limpeza relê o arquivo gerado: além do leitor do formato, uma varredura binária
procura assinaturas genéricas (JUMBF/C2PA, EXIF, XMP, APEv2, texto do x264/x265,
telemetria). Se alguma aparecer, o arquivo não sai como ``ok``.
"""

import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import zipfile
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

# tipo: (família, demuxer do ffmpeg, muxer do ffmpeg, MIME para o leitor C2PA)
TIPOS = {
    "mp4": ("midia", "mov", "mp4", "video/mp4"),
    "mov": ("midia", "mov", "mov", "video/quicktime"),
    "m4a": ("midia", "mov", "ipod", "audio/mp4"),
    "webm": ("midia", "matroska", "webm", None),
    "mkv": ("midia", "matroska", "matroska", None),
    "avi": ("midia", "avi", "avi", "video/avi"),
    "mp3": ("midia", "mp3", "mp3", "audio/mpeg"),
    "wav": ("midia", "wav", "wav", "audio/wav"),
    "ogg": ("midia", "ogg", "ogg", None),
    "flac": ("midia", "flac", "flac", "audio/flac"),
    "pdf": ("pdf", None, None, "application/pdf"),
    "docx": ("office", None, None, "docx"),
    "xlsx": ("office", None, None, "xlsx"),
    "pptx": ("office", None, None, "pptx"),
}
TIPOS_SUPORTADOS = tuple(TIPOS)

# Assinaturas binárias de um manifesto C2PA: caixa JUMBF de descrição com o UUID
# "c2pa" e a caixa ``uuid`` usada em MP4/MOV/M4A.
_JUMBF_C2PA = b"jumd" + bytes.fromhex("6332706100110010800000aa00389b71")
_UUID_MP4_C2PA = bytes.fromhex("d8fec3d61b0e483c92975828877ec481")
_ASSINATURAS_C2PA = (_JUMBF_C2PA, _UUID_MP4_C2PA)

# Releitura independente do leitor de cada formato: assinaturas que não podem sobrar
# em nenhum arquivo limpo. São longas o bastante para não aparecerem por acaso em dados
# comprimidos (a menor tem 6 bytes fixos).
_ASSINATURAS = (
    ("c2pa", re.compile(re.escape(_JUMBF_C2PA) + b"|" + re.escape(_UUID_MP4_C2PA))),
    ("jumbf", re.compile(rb"jumb.{4}jumd", re.DOTALL)),
    ("exif", re.compile(re.escape(b"Exif\x00\x00"))),
    ("xmp", re.compile(rb"http://ns\.adobe\.com/xap/1\.0/|adobe:ns:meta/")),
    ("apev2", re.compile(rb"APETAGEX")),
)
# Texto que o x264 e o x265 gravam no SEI (versão e opções do codificador).
_ASSINATURAS_CODIFICADOR = (
    ("x264", re.compile(rb"x264 - core")),
    ("x265", re.compile(rb"x265 \(build")),
)
# Só em mídia: versão do libavformat e telemetria de drones/câmeras de ação em legendas.
_ASSINATURAS_MIDIA = (
    ("lavf", re.compile(rb"Lavf\d+\.\d+\.\d+")),
    ("telemetria", re.compile(rb"(?i)\b(?:latitude|longitude)\b|GPS\s*\(\s*[-+]?\d")),
)
_SOBRA_VARREDURA = 64  # bytes repetidos entre blocos lidos (maior que qualquer assinatura)

# Etiquetas que o próprio ffmpeg escreve e não identificam origem.
_ETIQUETAS_NEUTRAS = {
    "major_brand": None,
    "minor_version": None,
    "compatible_brands": None,
    "language": {"und"},
    "handler_name": {"VideoHandler", "SoundHandler", "SubtitleHandler", ""},
    "vendor_id": {"[0][0][0][0]", "FFMP"},
    "duration": None,
}

# Matroska/WebM sempre gravam o muxer e a recodificação grava o codificador; com bitexact
# sobra só "Lavf" ou "Lavc <codificador>", sem versão, que não identifica a origem.
_ENCODER_NEUTRO = re.compile(r"Lav[cf]( [\w-]+)?")

# Marcas ISOBMFF de imagens (HEIF/HEIC, AVIF, CR3): usam a caixa ``ftyp`` como o MP4,
# mas são fotos e ficam com o comando ``semrastro``.
_MARCAS_IMAGEM = {
    b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"mif2", b"msf1",
    b"avif", b"avis", b"avio", b"crx ", b"jpgs", b"jpeg",
}  # fmt: skip

# Unidades SEI por codec (tipos de NAL), removidas com o filtro filter_units.
_SEI = {"h264": "6", "hevc": "39|40"}
_SEI_HEVC = (39, 40)

MAX_ENTRADAS_ZIP = 20_000
MAX_DESCOMPACTADO_ZIP = 2 * 1024**3
# Partes XML lidas inteiras na memória (core.xml, app.xml, .rels, [Content_Types].xml).
# Sem este teto, um DOCX de 1,5 MB com core.xml de 1,5 GiB de espaços levava a 3 GB de RAM.
MAX_PARTE_XML = 32 * 1024**2
# Partes de conteúdo (document.xml, planilhas, slides) e imagens internas verificadas.
MAX_PARTE_CONTEUDO = 256 * 1024**2

_NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_CORE = "/metadata/core-properties"
_REL_APP = "/extended-properties"
_REL_CUSTOM = "/custom-properties"
_REL_MINIATURA = "/metadata/thumbnail"

_CORE_VAZIO = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
    'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>'
).encode()
_APP_VAZIO = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
    'extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/'
    'docPropsVTypes"/>'
).encode()

# Partes removidas inteiras: comentários e seus autores, pessoas (coautoria), customXml
# (propriedades do SharePoint, rótulos de sensibilidade) e o histórico de revisões
# compartilhadas do Excel (com nomes de usuário).
_PARTES_REMOVIDAS = re.compile(
    r"word/(?:comments\w*|people)\.xml|ppt/(?:commentAuthors|authors)\.xml|ppt/comments/.+"
    r"|xl/comments\d*\.xml|xl/threadedComments/.+|xl/persons/.+|xl/revisions/.+"
    r"|customXml/.+",
    re.IGNORECASE,
)
_PARTES_COMENTARIOS = re.compile(r".*(?:comment|people|persons|authors).*", re.IGNORECASE)
# Relações externas que guardam caminhos da máquina de quem editou (file:///C:/Users/...).
_RELS_EXTERNAS_REMOVIDAS = ("/attachedTemplate", "/mailMergeSource", "/mailMergeHeaderSource")

_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_NS_DOCID = (
    "http://schemas.microsoft.com/office/word/2010/wordml",
    "http://schemas.microsoft.com/office/word/2012/wordml",
)
_NS_X15AC = "http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac"
_W_REVISAO = {
    "ins", "del", "moveFrom", "moveTo", "moveFromRangeStart", "moveFromRangeEnd",
    "moveToRangeStart", "moveToRangeEnd", "cellIns", "cellDel", "cellMerge",
}  # fmt: skip
_W_COMENTARIO = {"commentRangeStart", "commentRangeEnd", "commentReference"}
# Filtro barato antes de interpretar o XML (independe do prefixo usado no arquivo).
_MARCAS_XML = re.compile(
    rb"<[\w.-]+:(?:ins|del|moveFrom|moveTo|moveFromRange\w*|moveToRange\w*|cell(?:Ins|Del|Merge)"
    rb"|delText|delInstrText|\w+Change|commentRange\w+|commentReference|rsids|docId|mailMerge"
    rb"|absPath)[\s/>]|\s[\w.-]+:(?:rsid\w*|author|initials)\s*="
)

# Blocos PNG que só descrevem os pixels; os demais (texto, EXIF, C2PA...) são metadados.
_PNG_INOFENSIVOS = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"sBIT",
    b"pHYs", b"bKGD", b"iCCP",
}  # fmt: skip


class FerramentaAusente(RuntimeError):
    """Programa externo ou biblioteca opcional necessária não está instalada."""


# ---------------------------------------------------------------- detecção


def detectar_tipo(caminho) -> str | None:
    """Tipo pelo conteúdo (não pela extensão); ``None`` se não for suportado."""
    caminho = Path(caminho)
    with open(caminho, "rb") as f:
        b = f.read(4096)
        if b[:3] == b"ID3" and len(b) >= 10:
            # Etiqueta ID3v2 na frente (MP3, ou FLAC/WAV com etiqueta): olhar depois dela.
            tamanho = 10 + sum((x & 0x7F) << (7 * (3 - i)) for i, x in enumerate(b[6:10]))
            tamanho += 10 if b[5] & 0x10 else 0
            f.seek(tamanho)
            depois = f.read(4096)
            tipo = _tipo_por_cabecalho(depois) if len(depois) >= 12 else None
            return tipo if tipo in ("flac", "wav") else "mp3"
    if len(b) < 12:
        return None
    tipo = _tipo_por_cabecalho(b)
    if tipo or b[:4] != b"PK\x03\x04":
        return tipo
    try:
        with zipfile.ZipFile(caminho) as z:
            nomes = set(z.namelist())
    except (zipfile.BadZipFile, OSError):
        return None
    if "[Content_Types].xml" not in nomes:
        return None
    for parte, tipo in (
        ("word/document.xml", "docx"),
        ("xl/workbook.xml", "xlsx"),
        ("ppt/presentation.xml", "pptx"),
    ):
        if parte in nomes:
            return tipo
    return None


def _tipo_por_cabecalho(b) -> str | None:
    """Tipo pelos bytes iniciais (assinaturas dos contêineres)."""
    if b[4:8] == b"ftyp":
        marca = b[8:12]
        tamanho = int.from_bytes(b[:4], "big")
        compativeis = b[16 : min(max(tamanho, 16), len(b))]
        marcas = {marca} | {compativeis[i : i + 4] for i in range(0, len(compativeis) - 3, 4)}
        video = {b"isom", b"mp41", b"mp42", b"qt  ", b"M4A ", b"M4V ", b"3gp4", b"3gp5"}
        heif = b"mif1" in marcas or b"msf1" in marcas
        if marca in _MARCAS_IMAGEM or (heif and not marcas & video):
            return None
        if marca == b"qt  ":
            return "mov"
        if marca in (b"M4A ", b"M4B ", b"M4P ", b"F4A "):
            return "m4a"
        return "mp4"
    if b[4:8] in (b"moov", b"mdat", b"wide", b"free", b"skip"):
        return "mov"
    if b[:4] == b"\x1a\x45\xdf\xa3":
        return "webm" if b"webm" in b[:64] else "mkv"
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        return "wav"
    if b[:4] == b"RIFF" and b[8:12] == b"AVI ":
        return "avi"
    if b[:4] == b"OggS":
        return "ogg"
    if b[:4] == b"fLaC":
        return "flac"
    if b[:3] == b"ID3" or (b[0] == 0xFF and b[1] & 0xE0 == 0xE0 and (b[1] >> 1) & 3):
        return "mp3"
    if b"%PDF-" in b[:1024]:
        return "pdf"
    return None


def _assinatura_c2pa(caminho) -> bool:
    """Procura as assinaturas binárias de um manifesto C2PA, em blocos."""
    sobra = max(map(len, _ASSINATURAS_C2PA)) - 1
    anterior = b""
    with open(caminho, "rb") as f:
        while bloco := f.read(1 << 20):
            janela = anterior + bloco
            if any(a in janela for a in _ASSINATURAS_C2PA):
                return True
            anterior = janela[-sobra:]
    return False


def _procurar(fluxo, padroes) -> set:
    """Nomes das assinaturas encontradas num fluxo binário, lido em blocos."""
    achados = set()
    anterior = b""
    while bloco := fluxo.read(1 << 20):
        janela = anterior + bloco
        for nome, padrao in padroes:
            if nome not in achados and padrao.search(janela):
                achados.add(nome)
        anterior = janela[-_SOBRA_VARREDURA:]
    return achados


def _procurar_arquivo(caminho, padroes) -> set:
    with open(caminho, "rb") as f:
        return _procurar(f, padroes)


def _leitor_c2pa(caminho, mime) -> bool:
    if not mime:
        return False
    try:
        # Mesmo leitor da limpeza de imagens: nunca busca o manifesto remoto que o
        # arquivo aponte (sem isso, inspecionar um vídeo faria requisição à URL dele).
        from .detectores import leitor_c2pa_local
    except ImportError:
        return False
    try:
        with open(caminho, "rb") as f, leitor_c2pa_local(mime, f):
            return True
    except Exception:  # noqa: BLE001 - ausência, manifesto inválido ou formato recusado
        return False


def tem_c2pa(caminho, tipo=None) -> bool:
    """Presença de manifesto C2PA (leitor oficial ou assinatura binária)."""
    tipo = tipo or detectar_tipo(caminho)
    mime = TIPOS[tipo][3] if tipo in TIPOS else None
    return _assinatura_c2pa(caminho) or _leitor_c2pa(caminho, mime)


# ---------------------------------------------------------------- utilidades


def _publicar_temporario(tmp: Path, destino: Path):
    """Liga o temporário ao destino sem nunca sobrescrever um arquivo existente."""
    try:
        tmp.chmod(0o644)
        try:
            os.link(tmp, destino)
        except FileExistsError:
            raise
        except OSError:
            # Sistema de arquivos sem links (FAT/exFAT, alguns compartilhamentos de rede):
            # cópia com criação exclusiva, que também nunca sobrescreve.
            with open(tmp, "rb") as origem, open(destino, "xb") as saida:
                try:
                    shutil.copyfileobj(origem, saida, 1 << 20)
                except BaseException:
                    saida.close()
                    destino.unlink(missing_ok=True)
                    raise
    finally:
        tmp.unlink(missing_ok=True)


def _temporario(destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destino.parent, prefix=".semrastro-", delete=False) as t:
        return Path(t.name)


def _sem_caminhos(texto: str, *caminhos) -> str:
    """Troca caminhos absolutos pelo nome do arquivo (relatórios não devem expor pastas)."""
    for c in caminhos:
        c = Path(c)
        texto = texto.replace(str(c.resolve()), c.name).replace(str(c), c.name)
    return texto


def _diferenca(antes: dict, depois: dict, neutro, valores=True) -> tuple[list, list]:
    """Itens removidos e restantes. Sem ``valores``, só os nomes dos campos: o relatório
    não pode guardar o que o usuário pediu para apagar (GPS, autor, gerador)."""

    def item(k, v):
        return f"{k}={v}" if valores and v is not None else k

    removidos = [item(k, v) for k, v in antes.items() if k not in depois]
    restantes = [item(k, v) for k, v in depois.items() if not neutro(k, v)]
    return removidos, restantes


# ---------------------------------------------------------------- imagens internas


def _segmento_jpeg_metadado(marcador, corpo) -> str | None:
    """Nome do metadado de um segmento JPEG, ou ``None`` se ele descreve os pixels."""
    if marcador == 0xE0:
        return None if corpo.startswith(b"JFIF\x00") else "app0"
    if marcador == 0xE1:
        if corpo.startswith(b"Exif\x00\x00"):
            return "exif"
        return "xmp" if corpo.startswith(b"http://ns.adobe.com/") else "app1"
    if marcador == 0xE2:
        return None if corpo.startswith(b"ICC_PROFILE\x00") else "app2"
    if marcador == 0xEB:
        return "c2pa"
    if marcador == 0xED:
        return "iptc"
    if marcador == 0xEE:
        return None if corpo.startswith(b"Adobe") else "app14"
    if 0xE3 <= marcador <= 0xEF:
        return f"app{marcador - 0xE0}"
    if marcador == 0xFE:
        return "comentario"
    return None


def _jpeg_sem_metadados(dados: bytes) -> tuple[bytes, list]:
    """Remove do JPEG os segmentos de metadados (EXIF, XMP, IPTC, C2PA, comentários) e o
    que vem depois do fim da imagem, sem recomprimir. Mantém JFIF, ICC e Adobe (cores)."""
    n = len(dados)
    if dados[:2] != b"\xff\xd8":
        return dados, []
    saida = bytearray(b"\xff\xd8")
    achados = []
    pos = 2
    while pos < n:
        if dados[pos] != 0xFF:
            return dados, []  # estrutura inesperada: fica como está (a varredura confere)
        while pos < n and dados[pos] == 0xFF:
            pos += 1  # bytes de preenchimento
        if pos >= n:
            break
        marcador = dados[pos]
        pos += 1
        if marcador == 0xD9:
            saida += b"\xff\xd9"
            if pos < n:
                achados.append("dados_apos_o_fim")
            return bytes(saida), achados
        if marcador == 0x01 or 0xD0 <= marcador <= 0xD7:
            saida += bytes((0xFF, marcador))
            continue
        tamanho = int.from_bytes(dados[pos : pos + 2], "big")
        if tamanho < 2 or pos + tamanho > n:
            return dados, []
        nome = _segmento_jpeg_metadado(marcador, dados[pos + 2 : pos + tamanho])
        if nome:
            achados.append(nome)
        else:
            saida += bytes((0xFF, marcador)) + dados[pos : pos + tamanho]
        pos += tamanho
        if marcador == 0xDA:
            # Dados comprimidos da varredura: 0xFF só aparece seguido de 0x00 (escape) ou
            # de um marcador de reinício; qualquer outro byte inicia o próximo marcador.
            inicio = pos
            while True:
                pos = dados.find(b"\xff", pos)
                if pos < 0 or pos + 1 >= n:
                    saida += dados[inicio:]
                    return bytes(saida), achados
                seguinte = dados[pos + 1]
                if seguinte == 0x00 or 0xD0 <= seguinte <= 0xD7:
                    pos += 2
                    continue
                break
            saida += dados[inicio:pos]
    return bytes(saida), achados


def _blocos_png(dados: bytes) -> set:
    tipos = set()
    pos = 8
    while pos + 8 <= len(dados):
        tamanho = int.from_bytes(dados[pos : pos + 4], "big")
        tipo = dados[pos + 4 : pos + 8]
        tipos.add(tipo)
        pos += 12 + tamanho
        if tipo == b"IEND":
            if pos < len(dados):
                tipos.add(b"dados_apos_o_fim")
            break
    return tipos


def _png_metadados(dados: bytes) -> list:
    return sorted(t.decode("latin-1") for t in _blocos_png(dados) - _PNG_INOFENSIVOS)


def _png_sem_metadados(dados: bytes) -> tuple[bytes, list]:
    """PNG sem blocos de metadados, pela mesma limpeza do comando ``semrastro`` (plugin
    ``metadados``). O PNG é sem perdas: os pixels não mudam."""
    achados = _png_metadados(dados)
    if not achados:
        return dados, []
    from PIL import Image

    from .pipeline import executar

    with Image.open(io.BytesIO(dados), formats=["PNG"]) as img:
        img.load()
        return executar(img, ["metadados"]).png, achados


def _webp_sem_metadados(dados: bytes) -> tuple[bytes, list]:
    """WebP sem os blocos EXIF e XMP, sem recomprimir."""
    if dados[:4] != b"RIFF" or dados[8:12] != b"WEBP":
        return dados, []
    blocos, achados = [], []
    pos = 12
    while pos + 8 <= len(dados):
        tipo = dados[pos : pos + 4]
        tamanho = int.from_bytes(dados[pos + 4 : pos + 8], "little")
        fim = pos + 8 + tamanho + (tamanho & 1)
        if tipo in (b"EXIF", b"XMP "):
            achados.append("exif" if tipo == b"EXIF" else "xmp")
        else:
            blocos.append(bytearray(dados[pos:fim]))
        pos = fim
    if not achados:
        return dados, []
    for bloco in blocos:
        if bloco[:4] == b"VP8X" and len(bloco) > 8:
            bloco[8] &= 0xFF ^ 0x0C  # bandeiras "tem EXIF" e "tem XMP"
    corpo = b"WEBP" + b"".join(blocos)
    return b"RIFF" + len(corpo).to_bytes(4, "little") + corpo, achados


def _limpar_imagem(dados: bytes) -> tuple[bytes, list]:
    """Imagem sem metadados e a lista do que foi removido (vazia se não havia nada)."""
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return _png_sem_metadados(dados)
    if dados[:3] == b"\xff\xd8\xff":
        return _jpeg_sem_metadados(dados)
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return _webp_sem_metadados(dados)
    return dados, []


def _metadados_imagem(dados: bytes) -> list:
    """Metadados presentes numa imagem, sem alterá-la."""
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return _png_metadados(dados)
    if dados[:3] == b"\xff\xd8\xff":
        return _jpeg_sem_metadados(dados)[1]
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return _webp_sem_metadados(dados)[1]
    return []


def _e_imagem(cabecalho: bytes) -> bool:
    """PNG, JPEG ou WebP (formatos cujos metadados a limpeza interna sabe tirar)."""
    return (
        cabecalho[:8] == b"\x89PNG\r\n\x1a\n"
        or cabecalho[:3] == b"\xff\xd8\xff"
        or (cabecalho[:4] == b"RIFF" and cabecalho[8:12] == b"WEBP")
    )


def _orientacao_jpeg(dados: bytes) -> int:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(dados)) as img:
            return int(img.getexif().get(0x0112, 1))
    except Exception:  # noqa: BLE001 - só alimenta um aviso
        return 1


# ---------------------------------------------------------------- mídia


def _programa(nome):
    caminho = shutil.which(nome)
    if not caminho:
        raise FerramentaAusente(
            f"{nome} não encontrado. Instale o ffmpeg (ex.: sudo apt install ffmpeg) "
            "para limpar vídeo e áudio."
        )
    return caminho


def sondar(caminho, tipo) -> dict:
    """Saída do ffprobe (formato, fluxos e capítulos) com o demuxer forçado."""
    cmd = [
        _programa("ffprobe"),
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-f",
        TIPOS[tipo][1],
        "-show_format",
        "-show_streams",
        "-show_chapters",
        "-of",
        "json",
        f"file:{Path(caminho).resolve()}",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    if res.returncode:
        erro = _sem_caminhos(res.stderr.strip(), caminho)[-300:]
        raise ValueError(f"ffprobe não conseguiu ler o arquivo: {erro}")
    return json.loads(res.stdout or "{}")


def _fluxo_extra(s, manter_legendas=False) -> bool:
    """Fluxo descartado no remux: dados, anexos, capas e, por padrão, legendas."""
    mantidos = ("video", "audio", "subtitle") if manter_legendas else ("video", "audio")
    return s.get("codec_type") not in mantidos or bool(s.get("disposition", {}).get("attached_pic"))


def _itens_midia(sonda, manter_legendas=False) -> dict:
    itens = {}
    for k, v in sonda.get("format", {}).get("tags", {}).items():
        itens[f"formato:{k}"] = v
    for s in sonda.get("streams", []):
        i = s.get("index")
        if _fluxo_extra(s, manter_legendas):
            desc = s.get("codec_tag_string") or s.get("codec_name") or "?"
            itens[f"fluxo{i}:{s.get('codec_type', 'desconhecido')}({desc})"] = None
            continue
        for k, v in s.get("tags", {}).items():
            itens[f"fluxo{i}:{k}"] = v
    for c in sonda.get("chapters", []):
        itens[f"capitulo{c.get('id')}"] = c.get("tags", {}).get("title")
    return itens


def _neutro_midia(chave, valor) -> bool:
    if chave.startswith("capitulo") or "(" in chave:
        return False
    nome = chave.split(":", 1)[1].lower()
    if nome.startswith("_statistics") or nome.startswith("number_of_"):
        return True  # estatísticas que o muxer Matroska escreve
    if nome == "encoder" and _ENCODER_NEUTRO.fullmatch(str(valor)):
        return True
    permitidos = _ETIQUETAS_NEUTRAS.get(nome, ())
    return permitidos is None or valor in permitidos


def _comando_ffmpeg(entrada, saida, tipo, sonda, recodificar, remover_sei, manter_legendas=False):
    _, demux, mux, _ = TIPOS[tipo]
    cmd = [
        _programa("ffmpeg"),
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-protocol_whitelist",
        "file",
        "-f",
        demux,
        "-i",
        f"file:{Path(entrada).resolve()}",
    ]
    mantidos = [s for s in sonda.get("streams", []) if not _fluxo_extra(s, manter_legendas)]
    if not mantidos:
        raise ValueError("Nenhum fluxo de vídeo ou áudio para manter")
    for s in mantidos:
        cmd += ["-map", f"0:{s['index']}"]
    cmd += ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]
    if recodificar:
        if tipo == "webm":
            cmd += ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus"]
        elif any(s.get("codec_type") == "video" for s in mantidos):
            cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac"]
        cmd += ["-c:s", "copy", "-flags:v", "+bitexact", "-flags:a", "+bitexact"]
    else:
        cmd += ["-c", "copy"]
    sei = []
    if remover_sei:
        for saida_idx, s in enumerate(mantidos):
            recod = "vp9" if tipo == "webm" else "h264"
            codec = recod if recodificar and s.get("codec_type") == "video" else None
            codec = codec or s.get("codec_name")
            if s.get("codec_type") == "video" and codec in _SEI:
                cmd += [f"-bsf:{saida_idx}", f"filter_units=remove_types={_SEI[codec]}"]
                sei.append(saida_idx)
    if mux == "mp3":
        cmd += ["-id3v2_version", "0", "-write_id3v1", "0"]
    if mux in ("mp4", "mov", "ipod"):
        cmd += ["-write_tmcd", "0"]
    cmd += ["-f", mux, f"file:{Path(saida).resolve()}"]
    return cmd, sei


def _etiquetas_finais_mp3(caminho) -> tuple[int, list]:
    """Onde termina o áudio do MP3 e quais etiquetas vêm depois dele.

    O demuxer do ffmpeg não reconhece uma etiqueta APEv2 sem ID3v1 depois e a copia
    como se fosse áudio, então as etiquetas do fim são cortadas antes do remux.
    """
    fim = os.path.getsize(caminho)
    achados = []
    with open(caminho, "rb") as f:

        def ler(pos, n):
            f.seek(pos)
            return f.read(n)

        for _ in range(16):
            if fim >= 128 and ler(fim - 128, 3) == b"TAG":
                fim -= 128
                if fim >= 227 and ler(fim - 227, 4) == b"TAG+":
                    fim -= 227
                achados.append("ID3v1")
                continue
            if fim >= 32 and ler(fim - 32, 8) == b"APETAGEX":
                rodape = ler(fim - 32, 32)
                tamanho = int.from_bytes(rodape[12:16], "little")
                cabecalho = 32 if int.from_bytes(rodape[20:24], "little") & 0x80000000 else 0
                if 32 <= tamanho and tamanho + cabecalho <= fim:
                    fim -= tamanho + cabecalho
                    achados.append("APEv2")
                    continue
            if fim >= 15 and ler(fim - 9, 9) == b"LYRICS200":
                tamanho = ler(fim - 15, 6)
                if tamanho.isdigit() and int(tamanho) + 15 <= fim:
                    fim -= int(tamanho) + 15
                    achados.append("Lyrics3")
                    continue
            if fim >= 10 and ler(fim - 10, 3) == b"3DI":
                rodape = ler(fim - 10, 10)
                tamanho = 20 + sum((x & 0x7F) << (7 * (3 - i)) for i, x in enumerate(rodape[6:]))
                if tamanho <= fim:
                    fim -= tamanho
                    achados.append("ID3v2")
                    continue
            break
    return fim, achados


def _copiar_inicio(origem, destino, tamanho):
    with open(origem, "rb") as o, open(destino, "wb") as d:
        while tamanho > 0 and (bloco := o.read(min(1 << 20, tamanho))):
            d.write(bloco)
            tamanho -= len(bloco)


# Caixas MP4/MOV percorridas até o hvcC e o tamanho do cabeçalho fixo de cada uma.
_CAIXAS_ATE_HVCC = {
    b"moov": 0, b"trak": 0, b"mdia": 0, b"minf": 0, b"stbl": 0, b"stsd": 8,
    b"hvc1": 78, b"hev1": 78,
}  # fmt: skip


def _caixas(dados, inicio, fim):
    pos = inicio
    while pos + 8 <= fim:
        tamanho = int.from_bytes(dados[pos : pos + 4], "big")
        cabecalho = 8
        if tamanho == 1:
            tamanho = int.from_bytes(dados[pos + 8 : pos + 16], "big")
            cabecalho = 16
        elif tamanho == 0:
            tamanho = fim - pos
        if tamanho < cabecalho or pos + tamanho > fim:
            raise ValueError("Caixa MP4 inválida")
        yield dados[pos + 4 : pos + 8], pos, cabecalho, tamanho
        pos += tamanho


def _hvcc_sem_sei(corpo: bytes) -> tuple[bytes, int]:
    """Configuração HEVC (hvcC) sem os conjuntos de unidades SEI."""
    if len(corpo) < 23:
        return corpo, 0
    conjuntos, removidas, pos = [], 0, 23
    for _ in range(corpo[22]):
        tipo = corpo[pos] & 0x3F
        quantidade = int.from_bytes(corpo[pos + 1 : pos + 3], "big")
        fim = pos + 3
        for _ in range(quantidade):
            fim += 2 + int.from_bytes(corpo[fim : fim + 2], "big")
        if fim > len(corpo):
            raise ValueError("hvcC inválido")
        if tipo in _SEI_HEVC:
            removidas += quantidade
        else:
            conjuntos.append(corpo[pos:fim])
        pos = fim
    if not removidas:
        return corpo, 0
    return corpo[:22] + bytes([len(conjuntos)]) + b"".join(conjuntos) + corpo[pos:], removidas


def _reescrever_caixas(dados, inicio, fim) -> tuple[bytes, int]:
    partes, total = [], 0
    for tipo, pos, cabecalho, tamanho in _caixas(dados, inicio, fim):
        if tipo == b"hvcC":
            corpo, n = _hvcc_sem_sei(dados[pos + cabecalho : pos + tamanho])
        elif tipo in _CAIXAS_ATE_HVCC:
            fixo = pos + cabecalho + _CAIXAS_ATE_HVCC[tipo]
            filhos, n = _reescrever_caixas(dados, fixo, pos + tamanho)
            corpo = dados[pos + cabecalho : fixo] + filhos
        else:
            partes.append(dados[pos : pos + tamanho])
            continue
        total += n
        partes.append((8 + len(corpo)).to_bytes(4, "big") + tipo + corpo)
    return b"".join(partes), total


def _remover_sei_hvcc(caminho) -> int:
    """Tira os SEI (texto do x265) da caixa hvcC de um MP4/MOV, no próprio arquivo.

    O filter_units do ffmpeg só limpa os pacotes, não a configuração do fluxo. Como o
    remux grava o ``moov`` depois dos dados, encolher o ``moov`` não desloca os
    deslocamentos das amostras. Devolve quantas unidades SEI saíram.
    """
    tamanho = os.path.getsize(caminho)
    with open(caminho, "r+b") as f:
        pos, moov, dados_depois = 0, None, False
        while pos + 8 <= tamanho:
            f.seek(pos)
            cab = f.read(16)
            n = int.from_bytes(cab[:4], "big")
            tipo = cab[4:8]
            if n == 1:
                n = int.from_bytes(cab[8:16], "big")
            elif n == 0:
                n = tamanho - pos
            if n < 8 or pos + n > tamanho:
                return 0
            if tipo == b"moov":
                moov = (pos, n)
            elif tipo == b"mdat" and moov is not None:
                dados_depois = True
            pos += n
        if moov is None or dados_depois:
            return 0
        f.seek(moov[0])
        original = f.read(moov[1])
        novo, removidas = _reescrever_caixas(original, 0, len(original))
        if not removidas:
            return 0
        resto = f.read()
        f.seek(moov[0])
        f.write(novo + resto)
        f.truncate()
    return removidas


def _limpar_midia(
    entrada,
    saida,
    tipo,
    *,
    recodificar,
    remover_sei,
    timeout,
    manter_legendas=False,
    valores=True,
):
    sonda = sondar(entrada, tipo)
    antes = _itens_midia(sonda, manter_legendas)
    c2pa_antes = tem_c2pa(entrada, tipo)
    _, _, mux, _ = TIPOS[tipo]
    tmp = _temporario(saida)
    cortado = None
    extras = []
    try:
        fonte = entrada
        if tipo == "mp3":
            fim, etiquetas = _etiquetas_finais_mp3(entrada)
            if etiquetas:
                cortado = _temporario(saida)
                _copiar_inicio(entrada, cortado, fim)
                fonte = cortado
                extras += [f"etiqueta {e} no fim do arquivo" for e in etiquetas]
        cmd, sei = _comando_ffmpeg(
            fonte, tmp, tipo, sonda, recodificar, remover_sei, manter_legendas
        )
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if res.returncode:
            erro = _sem_caminhos(res.stderr.strip(), entrada, fonte, tmp)[-500:]
            raise RuntimeError(f"ffmpeg falhou: {erro}")
        hevc = any(
            s.get("codec_name") == "hevc" and not _fluxo_extra(s, manter_legendas)
            for s in sonda.get("streams", [])
        )
        if remover_sei and not recodificar and hevc and mux in ("mp4", "mov", "ipod"):
            if n := _remover_sei_hvcc(tmp):
                extras.append(f"SEI na configuração HEVC (hvcC): {n} unidade(s)")
        depois_sonda = sondar(tmp, tipo)
        padroes = _ASSINATURAS + _ASSINATURAS_MIDIA
        if remover_sei:
            padroes += _ASSINATURAS_CODIFICADOR
        assinaturas = _procurar_arquivo(tmp, padroes)
        finais = _etiquetas_finais_mp3(tmp)[1] if tipo == "mp3" else []
        _publicar_temporario(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)
        if cortado is not None:
            cortado.unlink(missing_ok=True)
    depois = _itens_midia(depois_sonda, manter_legendas)
    removidos, restantes = _diferenca(antes, depois, _neutro_midia, valores)
    removidos += extras
    c2pa_depois = tem_c2pa(saida, tipo)
    if c2pa_antes and not c2pa_depois:
        removidos.append("C2PA (manifesto JUMBF)")
    if c2pa_depois:
        restantes.append("C2PA (manifesto JUMBF)")
    if sei and not assinaturas & {"x264", "x265"}:
        removidos.append("SEI do codificador nos fluxos " + ",".join(map(str, sei)))
    restantes += [f"assinatura:{nome}" for nome in sorted(assinaturas)]
    restantes += [f"etiqueta {e} no fim do arquivo" for e in finais]
    mantidos = sum(1 for s in sonda.get("streams", []) if not _fluxo_extra(s, manter_legendas))
    legendas = sum(1 for s in sonda.get("streams", []) if s.get("codec_type") == "subtitle")
    avisos = []
    if len(depois_sonda.get("streams", [])) != mantidos:
        avisos.append("Número de fluxos mudou após o remux")
    if legendas and manter_legendas:
        avisos.append(f"{legendas} faixa(s) de legenda mantida(s): podem conter telemetria/GPS")
    elif legendas:
        avisos.append(
            f"{legendas} faixa(s) de legenda descartada(s): drones e câmeras gravam "
            "GPS e dados da câmera nelas (use --manter-legendas para mantê-las)"
        )
    return {
        "tipo": tipo,
        "familia": "midia",
        "modo": "recodificado" if recodificar else "remux sem recodificar",
        "removidos": removidos,
        "restantes": restantes,
        "avisos": avisos,
        "c2pa_antes": c2pa_antes,
        "c2pa_depois": c2pa_depois,
        "ok": not restantes and not c2pa_depois,
    }


# ---------------------------------------------------------------- PDF


def _pypdf():
    try:
        import pypdf
    except ImportError as exc:
        raise FerramentaAusente(
            "Limpar PDF requer a biblioteca opcional pypdf (pip install pypdf)."
        ) from exc
    return pypdf


def _filespec_c2pa(obj) -> bool:
    from pypdf.generic import DictionaryObject

    obj = obj.get_object() if hasattr(obj, "get_object") else obj
    if not isinstance(obj, DictionaryObject):
        return False
    rel = str(obj.get("/AFRelationship", ""))
    sub = str(obj.get("/Subtype", ""))
    ef = obj.get("/EF")
    if ef is not None:
        f = ef.get_object().get("/F")
        if f is not None:
            sub = sub or str(f.get_object().get("/Subtype", ""))
    return rel == "/C2PA_Manifest" or sub.lower() in ("/application/c2pa", "/application#2fc2pa")


def _varrer_pdf(raiz, visitar):
    """Percorre o grafo de objetos a partir do catálogo (cada objeto indireto uma vez)."""
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

    vistos = set()
    pilha = [raiz]
    while pilha:
        item = pilha.pop()
        if isinstance(item, IndirectObject):
            chave = (item.idnum, item.generation)
            if chave in vistos:
                continue
            vistos.add(chave)
            item = item.get_object()
        if isinstance(item, DictionaryObject):
            visitar(item)
            pilha.extend(v for k, v in item.items() if k != "/Parent")
        elif isinstance(item, ArrayObject):
            pilha.extend(item)


def _e_anotacao(d) -> bool:
    return "/Rect" in d and "/Subtype" in d and str(d.get("/Type", "/Annot")) == "/Annot"


def _autor_anotacao(d) -> bool:
    """``/T`` de uma anotação é o autor; em campos de formulário é o nome do campo."""
    return "/T" in d and str(d.get("/Subtype")) != "/Widget" and "/FT" not in d


def _acao_js(valor) -> bool:
    from pypdf.generic import DictionaryObject

    valor = valor.get_object() if hasattr(valor, "get_object") else valor
    return isinstance(valor, DictionaryObject) and str(valor.get("/S", "")) == "/JavaScript"


def _jpeg_pdf(d) -> bool:
    """Imagem embutida como JPEG puro (filtro /DCTDecode), com os bytes do arquivo."""
    from pypdf.generic import StreamObject

    if not isinstance(d, StreamObject) or str(d.get("/Subtype", "")) != "/Image":
        return False
    filtro = d.get("/Filter")
    filtro = filtro.get_object() if hasattr(filtro, "get_object") else filtro
    filtros = [str(x) for x in filtro] if isinstance(filtro, list) else [str(filtro)]
    return filtros == ["/DCTDecode"]


def _itens_pdf(leitor) -> dict:
    itens = {}
    info = leitor.trailer.get("/Info")
    if info is not None:
        for k, v in info.get_object().items():
            itens[f"info:{k.lstrip('/')}"] = str(v)[:200]
    contagem = Counter()
    jpeg = Counter()

    def visitar(d):
        if "/Metadata" in d:
            contagem["xmp"] += 1
        if "/PieceInfo" in d:
            contagem["pieceinfo"] += 1
        if "/LastModified" in d:
            contagem["lastmodified"] += 1
        if str(d.get("/Type", "")) in ("/Filespec", "/FileSpec") and _filespec_c2pa(d):
            contagem["c2pa"] += 1
        if _e_anotacao(d):
            contagem["anotacao_autor"] += _autor_anotacao(d)
            contagem["anotacao_data"] += any(k in d for k in ("/M", "/CreationDate"))
        contagem["javascript"] += sum(_acao_js(d[k]) for k in ("/OpenAction", "/A") if k in d)
        if "/AA" in d:
            contagem["javascript"] += sum(_acao_js(v) for v in d["/AA"].get_object().values())
        contagem["javascript"] += "/JavaScript" in d
        if _jpeg_pdf(d):
            jpeg.update(_jpeg_sem_metadados(d._data)[1])

    _varrer_pdf(leitor.trailer["/Root"], visitar)
    descricoes = {
        "xmp": "fluxo(s) /Metadata",
        "pieceinfo": "dicionário(s) /PieceInfo",
        "lastmodified": "data(s) /LastModified",
        "anotacao_autor": "anotação(ões) com autor",
        "anotacao_data": "anotação(ões) com data",
        "javascript": "ação(ões) JavaScript",
    }
    for chave, descricao in descricoes.items():
        if contagem[chave]:
            itens[chave] = f"{contagem[chave]} {descricao}"
    if contagem["c2pa"]:
        itens["c2pa"] = "arquivo associado C2PA_Manifest"
    for nome, n in sorted(jpeg.items()):
        itens[f"jpeg:{nome}"] = f"{n} imagem(ns)"
    return itens


def _limpar_arvore_nomes(no, remover):
    """Remove de uma árvore de nomes (EmbeddedFiles) as entradas C2PA."""
    from pypdf.generic import ArrayObject

    no = no.get_object()
    nomes = no.get("/Names")
    if nomes is not None:
        nomes = nomes.get_object()
        novos = ArrayObject()
        for i in range(0, len(nomes) - 1, 2):
            if remover(nomes[i + 1]):
                continue
            novos.extend([nomes[i], nomes[i + 1]])
        no[_nome("/Names")] = novos
    for filho in no.get("/Kids", []) or []:
        _limpar_arvore_nomes(filho, remover)


def _nome(nome):
    from pypdf.generic import NameObject

    return NameObject(nome)


def _limpar_pdf(entrada, saida, valores=True):
    pypdf = _pypdf()
    from pypdf.generic import ArrayObject, StreamObject

    leitor = pypdf.PdfReader(str(entrada))
    if leitor.is_encrypted:
        raise ValueError("PDF protegido por senha não é suportado")
    antes = _itens_pdf(leitor)
    c2pa_antes = "c2pa" in antes or tem_c2pa(entrada, "pdf")
    escritor = pypdf.PdfWriter(clone_from=leitor)
    escritor.metadata = None

    def visitar(d):
        for chave in ("/Metadata", "/PieceInfo", "/LastModified"):
            if chave in d:
                del d[chave]
        af = d.get("/AF")
        if af is not None:
            filtrado = ArrayObject(x for x in af.get_object() if not _filespec_c2pa(x))
            if filtrado:
                d[_nome("/AF")] = filtrado
            else:
                del d["/AF"]
        if _e_anotacao(d):
            if _autor_anotacao(d):
                del d["/T"]
            for chave in ("/M", "/CreationDate"):
                if chave in d:
                    del d[chave]
        for chave in ("/OpenAction", "/A"):
            if chave in d and _acao_js(d[chave]):
                del d[chave]
        if "/AA" in d:
            acoes = d["/AA"].get_object()
            for evento in [k for k, v in acoes.items() if _acao_js(v)]:
                del acoes[evento]
            if not acoes:
                del d["/AA"]
        if "/JavaScript" in d:
            del d["/JavaScript"]
        if _jpeg_pdf(d):
            limpo, achados = _jpeg_sem_metadados(d._data)
            if achados:
                # Os bytes do JPEG mudam só fora da varredura de pixels: sem recompressão.
                StreamObject.set_data(d, limpo)
                d.decoded_self = None

    raiz = escritor.root_object
    nomes = raiz.get("/Names")
    if nomes is not None and "/EmbeddedFiles" in nomes.get_object():
        nomes = nomes.get_object()
        anexos = nomes["/EmbeddedFiles"].get_object()
        _limpar_arvore_nomes(anexos, _filespec_c2pa)
        if not anexos.get("/Names") and not anexos.get("/Kids"):
            del nomes["/EmbeddedFiles"]
            if not nomes:
                del raiz["/Names"]
    _varrer_pdf(raiz, visitar)
    if "/Names" in raiz and not raiz["/Names"].get_object():
        del raiz["/Names"]
    # Objetos órfãos (Info, XMP e o manifesto antigos) seriam gravados mesmo sem referência.
    try:  # pypdf >= 7
        escritor.compress_identical_objects(remove_duplicates=False, remove_unreferenced=True)
    except TypeError:  # pypdf 5 e 6
        escritor.compress_identical_objects(remove_identicals=False, remove_orphans=True)
    escritor.generate_file_identifiers()
    buf = io.BytesIO()
    escritor.write(buf)
    tmp = _temporario(saida)
    try:
        tmp.write_bytes(buf.getvalue())
        depois = _itens_pdf(pypdf.PdfReader(str(tmp)))
        assinaturas = _procurar_arquivo(tmp, _ASSINATURAS)
        _publicar_temporario(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)
    c2pa_depois = "c2pa" in depois or tem_c2pa(saida, "pdf")
    removidos, restantes = _diferenca(antes, depois, lambda k, v: False, valores)
    if c2pa_depois and "c2pa" not in depois:
        restantes.append("c2pa")
    restantes += [f"assinatura:{nome}" for nome in sorted(assinaturas)]
    anexos = len(_nomes_anexos(saida, pypdf))
    avisos = [f"{anexos} arquivo(s) anexado(s) mantido(s)"] if anexos else []
    return {
        "tipo": "pdf",
        "familia": "pdf",
        "removidos": removidos,
        "restantes": restantes,
        "avisos": avisos,
        "c2pa_antes": c2pa_antes,
        "c2pa_depois": c2pa_depois,
        "ok": not restantes and not c2pa_depois,
    }


def _nomes_anexos(caminho, pypdf):
    try:
        return list(pypdf.PdfReader(str(caminho)).attachments)
    except Exception:  # noqa: BLE001 - anexos só entram como aviso
        return []


# ---------------------------------------------------------------- Office


def _ler_parte(z, nome, limite=None) -> bytes:
    """Lê uma parte do pacote; a parte grande demais derruba o arquivo."""
    limite = MAX_PARTE_XML if limite is None else limite
    if z.getinfo(nome).file_size > limite:
        raise ValueError(f"Parte {nome} grande demais para um documento Office")
    with z.open(nome) as f:
        # O tamanho declarado no zip pode mentir: lê no máximo um byte além do teto.
        dados = f.read(limite + 1)
    if len(dados) > limite:
        raise ValueError(f"Parte {nome} grande demais para um documento Office")
    return dados


def _ler_xml(z, nome):
    try:
        return ET.fromstring(_ler_parte(z, nome))
    except (KeyError, ET.ParseError):
        return None


def _rels_pacote(z) -> dict:
    """Mapa tipo-de-relação (sufixo) -> nome da parte, a partir de ``_rels/.rels``."""
    raiz = _ler_xml(z, "_rels/.rels")
    partes = {}
    if raiz is None:
        return partes
    for rel in raiz.findall(f"{{{_NS_REL}}}Relationship"):
        alvo = rel.get("Target", "").lstrip("/")
        tipo = rel.get("Type", "")
        for sufixo in (_REL_CORE, _REL_APP, _REL_CUSTOM, _REL_MINIATURA):
            if tipo.endswith(sufixo):
                partes[sufixo] = alvo
    return partes


def _propriedades(z, nome, prefixo) -> dict:
    raiz = _ler_xml(z, nome) if nome else None
    itens = {}
    if raiz is None:
        return itens
    for el in raiz.iter():
        if el is raiz:
            continue
        texto = (el.text or "").strip()
        if texto and not len(el):
            local = el.tag.split("}")[-1]
            chave = f"{prefixo}:{local}"
            while chave in itens:
                chave += "+"
            itens[chave] = texto[:200]
    return itens


def _e_c2pa_zip(nome: str) -> bool:
    baixo = nome.lower()
    return baixo.endswith(".c2pa") or (baixo.startswith("meta-inf/") and "c2pa" in baixo)


def _verificar_zip(z):
    infos = z.infolist()
    if len(infos) > MAX_ENTRADAS_ZIP:
        raise ValueError("Documento com entradas demais")
    if sum(i.file_size for i in infos) > MAX_DESCOMPACTADO_ZIP:
        raise ValueError("Documento grande demais depois de descompactado")
    for i in infos:
        if i.flag_bits & 0x1:
            raise ValueError("Documento Office criptografado não é suportado")


def _origem_rels(nome: str) -> str | None:
    """Parte dona de um arquivo de relações: ``word/_rels/document.xml.rels`` ->
    ``word/document.xml``; ``_rels/.rels`` -> ``""`` (o pacote)."""
    pasta, _, arquivo = nome.rpartition("/")
    if not arquivo.endswith(".rels") or not (pasta == "_rels" or pasta.endswith("/_rels")):
        return None
    return pasta[: -len("_rels")] + arquivo[: -len(".rels")]


def _alvo_rel(origem: str, alvo: str) -> str:
    alvo = unquote(alvo)
    if alvo.startswith("/"):
        return posixpath.normpath(alvo.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(origem), alvo))


def _plano_office(z) -> dict:
    """O que sai do pacote: partes removidas e relações cortadas em cada arquivo .rels."""
    nomes = z.namelist()
    partes = _rels_pacote(z)
    core = partes.get(_REL_CORE) or ("docProps/core.xml" if "docProps/core.xml" in nomes else None)
    app = partes.get(_REL_APP) or ("docProps/app.xml" if "docProps/app.xml" in nomes else None)
    remover = {n for n in nomes if _e_c2pa_zip(n)}
    for sufixo, padrao in ((_REL_CUSTOM, "docProps/custom.xml"), (_REL_MINIATURA, None)):
        alvo = partes.get(sufixo) or (padrao if padrao in nomes else None)
        if alvo:
            remover.add(alvo)
    conteudo = {n for n in nomes if _PARTES_REMOVIDAS.fullmatch(n) and not n.endswith("/")}
    remover |= conteudo
    relacoes = {}
    for n in nomes:
        origem = _origem_rels(n)
        raiz = _ler_xml(z, n) if origem is not None else None
        if raiz is None:
            continue
        relacoes[n] = (
            origem,
            [
                (
                    r.get("Id", ""),
                    r.get("Type", ""),
                    r.get("Target", ""),
                    r.get("TargetMode", "") == "External",
                )
                for r in raiz.findall(f"{{{_NS_REL}}}Relationship")
            ],
        )
    # Comentários antigos do Excel: o desenho VML com as caixas de texto sai junto.
    for origem, lista in relacoes.values():
        internos = [(t, _alvo_rel(origem, a)) for _, t, a, ext in lista if not ext]
        if any(t.endswith("/comments") and a in remover for t, a in internos):
            vml = {a for t, a in internos if t.endswith("/vmlDrawing")}
            conteudo |= vml
            remover |= vml
    for n, (origem, _) in relacoes.items():
        if origem in remover:
            remover.add(n)  # relações de uma parte removida
    cortes, externas = {}, []
    for n, (origem, lista) in relacoes.items():
        if n in remover:
            continue
        for rid, tipo, alvo, externo in lista:
            if externo:
                if tipo.endswith(_RELS_EXTERNAS_REMOVIDAS):
                    cortes.setdefault(n, set()).add(rid)
                    externas.append(f"{origem or 'pacote'}:{tipo.rsplit('/', 1)[-1]}")
            elif _alvo_rel(origem, alvo) in remover:
                cortes.setdefault(n, set()).add(rid)
    # Diretório (META-INF/, customXml/...) que ficou vazio também sai.
    restos = {n for n in nomes if n not in remover}
    for n in list(restos):
        if n.endswith("/") and not any(o != n and o.startswith(n) for o in restos):
            remover.add(n)
    return {
        "core": core,
        "app": app,
        "remover": remover,
        "conteudo": sorted(conteudo),
        "cortes": cortes,
        "origens": {relacoes[n][0]: ids for n, ids in cortes.items()},
        "externas": sorted(set(externas)),
    }


def _ns_local(nome: str) -> tuple[str, str]:
    if nome[:1] == "{":
        ns, _, local = nome[1:].partition("}")
        return ns, local
    return "", nome


def _categoria_elemento(el) -> str | None:
    if not isinstance(el.tag, str):
        return None
    ns, local = _ns_local(el.tag)
    if ns == _NS_W:
        if local in _W_REVISAO or local.endswith("Change"):
            return "revisoes"
        if local in ("delText", "delInstrText"):
            return "texto_apagado"
        if local in _W_COMENTARIO:
            return "comentarios"
        if local == "rsids":
            return "rsid"
        if local == "mailMerge":
            return "mala_direta"
    elif ns in _NS_DOCID and local == "docId":
        return "id_documento"
    elif ns == _NS_X15AC and local == "absPath":
        return "caminho_absoluto"
    return None


def _categoria_atributo(nome: str) -> str | None:
    ns, local = _ns_local(nome)
    if ns != _NS_W:
        return None
    if local.startswith("rsid"):
        return "rsid"
    return "autoria" if local in ("author", "initials") else None


def _relacao_cortada(el, ids) -> bool:
    return bool(ids) and any(
        nome.startswith(f"{{{_NS_R}}}") and valor in ids for nome, valor in el.attrib.items()
    )


def _analisar_xml(raiz, ids=frozenset()) -> Counter:
    """Revisões, comentários, autores e caminhos locais num XML do Office."""
    contagem = Counter()
    for el in raiz.iter():
        if categoria := _categoria_elemento(el):
            contagem[categoria] += 1
        for nome in el.attrib:
            if categoria := _categoria_atributo(nome):
                contagem[categoria] += 1
        if isinstance(el.tag, str) and _relacao_cortada(el, ids):
            contagem["relacao_removida"] += 1
    return contagem


def _limpar_arvore(raiz, ids=frozenset()):
    """Aceita as revisões (inserções ficam, exclusões somem com o texto apagado) e tira
    comentários, rsid, autores, caminhos locais e elementos de relações cortadas."""
    pais = {filho: pai for pai in raiz.iter() for filho in pai}

    def tirar(el):
        pai = pais.get(el)
        if pai is not None and el in pai:
            pai.remove(el)

    def local_pai(el):
        pai = pais.get(el)
        return _ns_local(pai.tag)[1] if pai is not None and isinstance(pai.tag, str) else ""

    # Exclusões primeiro: o que foi inserido e depois apagado some junto.
    for el in list(raiz.iter()):
        ns, local = _ns_local(el.tag) if isinstance(el.tag, str) else ("", "")
        if ns != _NS_W or local not in ("del", "moveFrom", "cellDel"):
            continue
        if local_pai(el) == "trPr":
            tirar(pais[el])  # linha de tabela excluída
        elif local_pai(el) in ("rPr", "tcPr") or local == "cellDel":
            tirar(el)  # só a marca (fim de parágrafo ou célula)
        else:
            tirar(el)  # trecho apagado, com o texto
    for el in list(raiz.iter()):
        if not isinstance(el.tag, str):
            continue
        ns, local = _ns_local(el.tag)
        categoria = _categoria_elemento(el)
        if ns == _NS_W and local in ("ins", "moveTo") and local_pai(el) not in ("rPr", "trPr"):
            # Inserção aceita: o conteúdo fica no lugar da marca.
            pai = pais.get(el)
            if pai is not None and el in pai:
                i = list(pai).index(el)
                pai.remove(el)
                for k, filho in enumerate(list(el)):
                    pai.insert(i + k, filho)
                    pais[filho] = pai
        elif categoria is not None or _relacao_cortada(el, ids):
            tirar(el)
            pai = pais.get(el)
            if categoria == "caminho_absoluto" and pai is not None and not len(pai):
                # mc:AlternateContent que só existia para o absPath.
                alternativo = pais.get(pai)
                if alternativo is not None and _ns_local(alternativo.tag) == (
                    _NS_MC,
                    "AlternateContent",
                ):
                    if not any(len(x) for x in alternativo):
                        tirar(alternativo)
        for nome in [n for n in el.attrib if _categoria_atributo(n)]:
            del el.attrib[nome]


def _ler_xml_com_ns(dados: bytes):
    """Árvore e as declarações de namespace (prefixo, URI) na ordem do arquivo."""
    declaracoes = []
    leitura = ET.iterparse(io.BytesIO(dados), events=("start-ns",))
    for _evento, par in leitura:
        declaracoes.append(par)
    return leitura.root, declaracoes


def _xml_com_ns(raiz, declaracoes) -> bytes:
    """Serializa mantendo os prefixos originais e todas as declarações da raiz.

    O ``mc:Ignorable="w14 w15"`` cita prefixos pelo nome: se o ElementTree renomear ou
    omitir uma declaração não usada, o Word recusa o arquivo.
    """
    sem_ns = any(isinstance(e.tag, str) and e.tag[:1] != "{" for e in raiz.iter())
    primeiros = {}
    for prefixo, uri in declaracoes:
        primeiros.setdefault(prefixo, uri)
    for prefixo, uri in primeiros.items():
        if prefixo == "xml" or re.fullmatch(r"ns\d+", prefixo) or (prefixo == "" and sem_ns):
            continue
        ET.register_namespace(prefixo, uri)
    saida = ET.tostring(raiz, encoding="UTF-8", xml_declaration=True)
    inicio = re.search(rb"<(?![?!])[^\s/>]+", saida)
    fim = saida.index(b">", inicio.end())
    abertura = saida[inicio.end() : fim]
    declarados = {p.decode() for p in re.findall(rb"xmlns:([^=\s]+)\s*=", abertura)}
    faltam = "".join(
        f" xmlns:{p}={quoteattr(u)}"
        for p, u in primeiros.items()
        if p and p != "xml" and p not in declarados
    )
    return saida[: inicio.end()] + faltam.encode() + saida[inicio.end() :]


def _limpar_xml_office(dados: bytes, ids=frozenset()) -> tuple[bytes | None, Counter]:
    """XML limpo (``None`` se não havia nada a mudar) e o que foi encontrado."""
    if not ids and not _MARCAS_XML.search(dados):
        return None, Counter()
    try:
        raiz, declaracoes = _ler_xml_com_ns(dados)
    except ET.ParseError:
        return None, Counter()
    achados = _analisar_xml(raiz, ids)
    if not achados:
        return None, achados
    _limpar_arvore(raiz, ids)
    return _xml_com_ns(raiz, declaracoes), achados


def _e_xml_conteudo(nome: str, plano) -> bool:
    return (
        nome.lower().endswith(".xml")
        and nome not in plano["remover"]
        and nome not in (plano["core"], plano["app"], "[Content_Types].xml")
    )


def _cabecalho_parte(z, info) -> bytes:
    with z.open(info) as f:
        return f.read(4096)


def _midia_av(nome: str, cabecalho: bytes) -> str | None:
    """Tipo de vídeo/áudio de uma parte da pasta de mídia (vídeo em apresentação)."""
    if "/media/" not in nome.lower() or len(cabecalho) < 12:
        return None
    tipo = _tipo_por_cabecalho(cabecalho)
    if tipo == "mp3" and not nome.lower().endswith(".mp3"):
        return None  # o sincronismo de quadro MP3 (0xFFE) aparece em outros binários
    return tipo if tipo and TIPOS[tipo][0] == "midia" else None


def _itens_office(caminho) -> dict:
    with zipfile.ZipFile(caminho) as z:
        _verificar_zip(z)
        plano = _plano_office(z)
        partes = _rels_pacote(z)
        nomes = z.namelist()
        itens = {}
        itens.update(_propriedades(z, partes.get(_REL_CORE, "docProps/core.xml"), "core"))
        itens.update(_propriedades(z, partes.get(_REL_APP, "docProps/app.xml"), "app"))
        custom = partes.get(_REL_CUSTOM) or (
            "docProps/custom.xml" if "docProps/custom.xml" in nomes else None
        )
        if custom and custom in nomes:
            itens[custom] = None
        mini = partes.get(_REL_MINIATURA)
        if mini and mini in nomes:
            itens[f"miniatura:{mini}"] = None
        for n in nomes:
            if _e_c2pa_zip(n) and not n.endswith("/"):
                itens[f"c2pa:{n}"] = None
        if z.comment:
            itens["comentario_zip"] = z.comment.decode("utf-8", "replace")[:200]
        for n in plano["conteudo"]:
            itens[f"parte:{n}"] = None
        for externa in plano["externas"]:
            itens[f"relacao_externa:{externa}"] = None
        for info in z.infolist():
            nome = info.filename
            if nome in plano["remover"] or nome.endswith("/"):
                continue
            cabecalho = _cabecalho_parte(z, info)
            xml, imagem = _e_xml_conteudo(nome, plano), _e_imagem(cabecalho)
            if info.file_size > MAX_PARTE_CONTEUDO and (xml or imagem):
                itens[f"nao_verificada:{nome}"] = "parte grande demais"
            elif xml:
                ids = plano["origens"].get(nome, frozenset())
                _, achados = _limpar_xml_office(_ler_parte(z, nome, MAX_PARTE_CONTEUDO), ids)
                for categoria, n in sorted(achados.items()):
                    if categoria != "relacao_removida":
                        itens[f"{categoria}:{nome}"] = str(n)
            elif imagem:
                dados = _ler_parte(z, nome, MAX_PARTE_CONTEUDO)
                if achados := _metadados_imagem(dados):
                    itens[f"midia:{nome}"] = ", ".join(achados)
            with z.open(info) as f:
                if assinaturas := _procurar(f, _ASSINATURAS + _ASSINATURAS_CODIFICADOR):
                    itens[f"assinatura:{nome}"] = ", ".join(sorted(assinaturas))
    return itens


def _xml_sem(dados, tag, atributo, valores) -> bytes:
    """Remove elementos ``tag`` cujo ``atributo`` está em ``valores``."""
    ns = tag.split("}")[0].lstrip("{")
    ET.register_namespace("", ns)
    raiz = ET.fromstring(dados)
    for el in list(raiz):
        if el.tag == tag and el.get(atributo, "").lstrip("/") in valores:
            raiz.remove(el)
    return ET.tostring(raiz, xml_declaration=True, encoding="UTF-8")


def _limpar_midia_interna(zin, info, pasta, tipo, opcoes) -> tuple[Path | None, dict | None, str]:
    """Vídeo ou áudio dentro do pacote, limpo pelo mesmo remux dos arquivos soltos."""
    entrada = Path(pasta) / f"entrada.{tipo}"
    saida = Path(pasta) / f"saida.{tipo}"
    saida.unlink(missing_ok=True)
    with zin.open(info) as origem, open(entrada, "wb") as destino:
        shutil.copyfileobj(origem, destino, 1 << 20)
    try:
        return saida, _limpar_midia(entrada, saida, tipo, valores=False, **opcoes), ""
    except (FerramentaAusente, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        return None, None, str(e)[:200]
    finally:
        entrada.unlink(missing_ok=True)


def _limpar_office(entrada, saida, tipo, *, remover_sei=True, timeout=3600, valores=True):
    antes = _itens_office(entrada)
    c2pa_antes = any(k.startswith("c2pa:") for k in antes) or _leitor_c2pa(entrada, TIPOS[tipo][3])
    opcoes = {"recodificar": False, "remover_sei": remover_sei, "timeout": timeout}
    tmp = _temporario(saida)
    extras, restos, avisos_midia, revisadas = [], [], [], []
    try:
        with zipfile.ZipFile(entrada) as zin, TemporaryDirectory() as pasta:
            _verificar_zip(zin)
            plano = _plano_office(zin)
            remover = plano["remover"]
            with zipfile.ZipFile(tmp, "w") as zout:
                for info in zin.infolist():
                    nome = info.filename
                    if nome in remover:
                        continue
                    novo = zipfile.ZipInfo(nome, date_time=(1980, 1, 1, 0, 0, 0))
                    novo.compress_type = info.compress_type
                    novo.create_system = 0
                    novo.external_attr = 0o40755 << 16 if nome.endswith("/") else 0
                    cabecalho = b"" if nome.endswith("/") else _cabecalho_parte(zin, info)
                    tipo_av = _midia_av(nome, cabecalho)
                    grande = info.file_size > MAX_PARTE_CONTEUDO
                    if nome == plano["core"]:
                        dados = _CORE_VAZIO
                    elif nome == plano["app"]:
                        dados = _APP_VAZIO
                    elif nome in plano["cortes"]:
                        dados = _xml_sem(
                            _ler_parte(zin, nome),
                            f"{{{_NS_REL}}}Relationship",
                            "Id",
                            plano["cortes"][nome],
                        )
                    elif nome == "[Content_Types].xml":
                        dados = _xml_sem(
                            _ler_parte(zin, nome), f"{{{_NS_CT}}}Override", "PartName", remover
                        )
                    elif _e_xml_conteudo(nome, plano) and not grande:
                        original = _ler_parte(zin, nome, MAX_PARTE_CONTEUDO)
                        ids = plano["origens"].get(nome, frozenset())
                        limpo, achados = _limpar_xml_office(original, ids)
                        dados = original if limpo is None else limpo
                        if achados["revisoes"]:
                            revisadas.append(nome)
                    elif tipo_av and not grande:
                        arquivo, rel, erro = _limpar_midia_interna(
                            zin, info, pasta, tipo_av, opcoes
                        )
                        if arquivo is None:
                            restos.append(f"midia:{nome} (não limpa: {erro})")
                        else:
                            extras += [f"midia:{nome}:{x}" for x in rel["removidos"]]
                            restos += [f"midia:{nome}:{x}" for x in rel["restantes"]]
                            if rel["c2pa_depois"]:
                                restos.append(f"midia:{nome}:C2PA")
                            with open(arquivo, "rb") as origem, zout.open(novo, "w") as d:
                                shutil.copyfileobj(origem, d, 1 << 20)
                            arquivo.unlink(missing_ok=True)
                            continue
                        dados = None
                    elif not grande and _e_imagem(cabecalho):
                        original = _ler_parte(zin, nome, MAX_PARTE_CONTEUDO)
                        try:
                            dados, achados = _limpar_imagem(original)
                        except Exception as exc:  # noqa: BLE001 - imagem que o Pillow recusa
                            dados, achados = original, []
                            restos.append(f"midia:{nome} (não limpa: {type(exc).__name__})")
                        if "exif" in achados and _orientacao_jpeg(original) != 1:
                            avisos_midia.append(nome)
                    else:
                        dados = None
                    if dados is None:
                        with zin.open(info) as origem, zout.open(novo, "w") as destino:
                            shutil.copyfileobj(origem, destino, 1 << 20)
                        continue
                    zout.writestr(novo, dados)
        depois = _itens_office(tmp)
        with zipfile.ZipFile(tmp) as z:
            if z.testzip() is not None:
                raise RuntimeError("Zip gerado está corrompido")
        _publicar_temporario(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)
    removidos, restantes = _diferenca(antes, depois, lambda k, v: False, valores)
    removidos += extras
    restantes += restos
    c2pa_depois = any(k.startswith("c2pa:") for k in depois) or _leitor_c2pa(saida, TIPOS[tipo][3])
    removidos.append("datas internas do zip")
    avisos = []
    comentarios = [n for n in plano["conteudo"] if _PARTES_COMENTARIOS.fullmatch(n)]
    if comentarios:
        avisos.append(
            "Autores de comentários/revisões removidos junto com os comentários: "
            + ", ".join(comentarios)
        )
    if revisadas:
        avisos.append(
            "Revisões controladas aceitas (inserções mantidas, exclusões descartadas): "
            + ", ".join(revisadas)
        )
    if avisos_midia:
        avisos.append(
            "Orientação EXIF removida (a imagem pode aparecer girada): " + ", ".join(avisos_midia)
        )
    return {
        "tipo": tipo,
        "familia": "office",
        "removidos": removidos,
        "restantes": restantes,
        "avisos": avisos,
        "c2pa_antes": c2pa_antes,
        "c2pa_depois": c2pa_depois,
        "ok": not restantes and not c2pa_depois,
    }


# ---------------------------------------------------------------- API


def inspecionar(caminho) -> dict:
    """Lista os metadados e rótulos de origem encontrados, sem alterar nada."""
    caminho = Path(caminho)
    tipo = detectar_tipo(caminho)
    if tipo is None:
        raise ValueError("Formato não suportado")
    familia = TIPOS[tipo][0]
    if familia == "midia":
        itens = _itens_midia(sondar(caminho, tipo))
    elif familia == "pdf":
        itens = _itens_pdf(_pypdf().PdfReader(str(caminho)))
    else:
        itens = _itens_office(caminho)
    return {"tipo": tipo, "familia": familia, "itens": itens, "c2pa": tem_c2pa(caminho, tipo)}


def limpar_arquivo(
    entrada,
    saida,
    *,
    recodificar=False,
    remover_sei=True,
    timeout=3600,
    manter_legendas=False,
    valores=True,
) -> dict:
    """Grava em ``saida`` (que não pode existir) a cópia limpa de ``entrada``.

    Retorna o relatório: tipo, removidos, restantes, avisos, c2pa_antes, c2pa_depois e
    ``ok`` (nada de origem sobrou na releitura do arquivo gerado). Com ``valores=False``
    o relatório lista só os nomes dos campos, sem o conteúdo removido.
    """
    entrada, saida = Path(entrada), Path(saida)
    if saida.exists() or saida.is_symlink():
        raise FileExistsError(f"Destino já existe: {saida}")
    if entrada.resolve() == saida.resolve():
        raise ValueError("Entrada e saída são o mesmo arquivo")
    tipo = detectar_tipo(entrada)
    if tipo is None:
        raise ValueError("Formato não suportado (vídeo, áudio, PDF, DOCX, XLSX ou PPTX)")
    familia = TIPOS[tipo][0]
    if familia == "midia":
        return _limpar_midia(
            entrada,
            saida,
            tipo,
            recodificar=recodificar,
            remover_sei=remover_sei,
            timeout=timeout,
            manter_legendas=manter_legendas,
            valores=valores,
        )
    if familia == "pdf":
        return _limpar_pdf(entrada, saida, valores)
    return _limpar_office(
        entrada, saida, tipo, remover_sei=remover_sei, timeout=timeout, valores=valores
    )


__all__ = [
    "TIPOS_SUPORTADOS",
    "FerramentaAusente",
    "detectar_tipo",
    "inspecionar",
    "limpar_arquivo",
    "sondar",
    "tem_c2pa",
]
