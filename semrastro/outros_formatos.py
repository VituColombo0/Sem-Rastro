"""Limpeza de metadados e proveniência (C2PA) em vídeo, áudio, PDF e documentos Office.

Só trata metadados, manifestos C2PA e rótulos de origem. Não tenta remover marcas
d'água embutidas no sinal de vídeo ou áudio.

- Vídeo e áudio: remux com ffmpeg sem recodificar (``-c copy``), descartando metadados
  globais e por fluxo, capítulos, fluxos de dados, anexos e capas. O ffmpeg não copia
  caixas desconhecidas (``uuid`` C2PA, XMP), então o manifesto some no remux.
  Opcionalmente também remove as unidades SEI de H.264/HEVC (texto do codificador).
- PDF: reescrito com pypdf (dependência opcional) sem dicionário Info, sem XMP, sem
  PieceInfo e sem o arquivo associado C2PA; o histórico de atualizações some.
- DOCX/XLSX/PPTX: o zip é reescrito zerando ``docProps/core.xml`` e ``app.xml``,
  removendo ``custom.xml``, a miniatura e o manifesto C2PA (``META-INF/*.c2pa``), com
  datas internas fixas.

Cada limpeza relê o arquivo gerado e informa o que foi removido e o que sobrou.
"""

import io
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET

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

MAX_ENTRADAS_ZIP = 20_000
MAX_DESCOMPACTADO_ZIP = 2 * 1024**3
# Partes XML lidas inteiras na memória (core.xml, app.xml, .rels, [Content_Types].xml).
# Sem este teto, um DOCX de 1,5 MB com core.xml de 1,5 GiB de espaços levava a 3 GB de RAM.
MAX_PARTE_XML = 32 * 1024**2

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

# Partes que guardam autoria de comentários e revisões: não são alteradas, só avisadas.
_PARTES_AUTORIA = (
    "word/comments.xml",
    "word/people.xml",
    "ppt/commentAuthors.xml",
    "xl/persons/person.xml",
)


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


def _diferenca(antes: dict, depois: dict, neutro) -> tuple[list, list]:
    removidos = [f"{k}={v}" if v is not None else k for k, v in antes.items() if k not in depois]
    restantes = [f"{k}={v}" if v is not None else k for k, v in depois.items() if not neutro(k, v)]
    return removidos, restantes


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


def _fluxo_extra(s) -> bool:
    tipo = s.get("codec_type")
    return tipo not in ("video", "audio", "subtitle") or bool(
        s.get("disposition", {}).get("attached_pic")
    )


def _itens_midia(sonda) -> dict:
    itens = {}
    for k, v in sonda.get("format", {}).get("tags", {}).items():
        itens[f"formato:{k}"] = v
    for s in sonda.get("streams", []):
        i = s.get("index")
        if _fluxo_extra(s):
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


def _comando_ffmpeg(entrada, saida, tipo, sonda, recodificar, remover_sei):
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
    mantidos = [s for s in sonda.get("streams", []) if not _fluxo_extra(s)]
    if not mantidos:
        raise ValueError("Nenhum fluxo de vídeo, áudio ou legenda para manter")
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


def _limpar_midia(entrada, saida, tipo, *, recodificar, remover_sei, timeout):
    sonda = sondar(entrada, tipo)
    antes = _itens_midia(sonda)
    c2pa_antes = tem_c2pa(entrada, tipo)
    tmp = _temporario(saida)
    try:
        cmd, sei = _comando_ffmpeg(entrada, tmp, tipo, sonda, recodificar, remover_sei)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if res.returncode:
            erro = _sem_caminhos(res.stderr.strip(), entrada, tmp)[-500:]
            raise RuntimeError(f"ffmpeg falhou: {erro}")
        depois_sonda = sondar(tmp, tipo)
        _publicar_temporario(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)
    depois = _itens_midia(depois_sonda)
    removidos, restantes = _diferenca(antes, depois, _neutro_midia)
    c2pa_depois = tem_c2pa(saida, tipo)
    if c2pa_antes and not c2pa_depois:
        removidos.append("C2PA (manifesto JUMBF)")
    if c2pa_depois:
        restantes.append("C2PA (manifesto JUMBF)")
    if sei:
        removidos.append("SEI do codificador nos fluxos " + ",".join(map(str, sei)))
    mantidos = sum(1 for s in sonda.get("streams", []) if not _fluxo_extra(s))
    avisos = []
    if len(depois_sonda.get("streams", [])) != mantidos:
        avisos.append("Número de fluxos mudou após o remux")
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


def _itens_pdf(leitor) -> dict:
    itens = {}
    info = leitor.trailer.get("/Info")
    if info is not None:
        for k, v in info.get_object().items():
            itens[f"info:{k.lstrip('/')}"] = str(v)[:200]
    contagem = {"xmp": 0, "pieceinfo": 0, "c2pa": 0}

    def visitar(d):
        if "/Metadata" in d:
            contagem["xmp"] += 1
        if "/PieceInfo" in d:
            contagem["pieceinfo"] += 1
        if str(d.get("/Type", "")) in ("/Filespec", "/FileSpec") and _filespec_c2pa(d):
            contagem["c2pa"] += 1

    _varrer_pdf(leitor.trailer["/Root"], visitar)
    if contagem["xmp"]:
        itens["xmp"] = f"{contagem['xmp']} fluxo(s) /Metadata"
    if contagem["pieceinfo"]:
        itens["pieceinfo"] = f"{contagem['pieceinfo']} dicionário(s) /PieceInfo"
    if contagem["c2pa"]:
        itens["c2pa"] = "arquivo associado C2PA_Manifest"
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


def _limpar_pdf(entrada, saida):
    pypdf = _pypdf()
    from pypdf.generic import ArrayObject

    leitor = pypdf.PdfReader(str(entrada))
    if leitor.is_encrypted:
        raise ValueError("PDF protegido por senha não é suportado")
    antes = _itens_pdf(leitor)
    c2pa_antes = "c2pa" in antes or tem_c2pa(entrada, "pdf")
    escritor = pypdf.PdfWriter(clone_from=leitor)
    escritor.metadata = None

    def visitar(d):
        for chave in ("/Metadata", "/PieceInfo"):
            if chave in d:
                del d[chave]
        af = d.get("/AF")
        if af is not None:
            filtrado = ArrayObject(x for x in af.get_object() if not _filespec_c2pa(x))
            if filtrado:
                d[_nome("/AF")] = filtrado
            else:
                del d["/AF"]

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
        _publicar_temporario(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)
    c2pa_depois = "c2pa" in depois or tem_c2pa(saida, "pdf")
    removidos, restantes = _diferenca(antes, depois, lambda k, v: False)
    if c2pa_depois and "c2pa" not in depois:
        restantes.append("c2pa")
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


def _ler_parte(z, nome) -> bytes:
    """Lê uma parte pequena do pacote; a parte grande demais derruba o arquivo."""
    if z.getinfo(nome).file_size > MAX_PARTE_XML:
        raise ValueError(f"Parte {nome} grande demais para um documento Office")
    with z.open(nome) as f:
        # O tamanho declarado no zip pode mentir: lê no máximo um byte além do teto.
        dados = f.read(MAX_PARTE_XML + 1)
    if len(dados) > MAX_PARTE_XML:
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


def _itens_office(caminho) -> dict:
    with zipfile.ZipFile(caminho) as z:
        _verificar_zip(z)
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


def _limpar_office(entrada, saida, tipo):
    antes = _itens_office(entrada)
    c2pa_antes = any(k.startswith("c2pa:") for k in antes) or _leitor_c2pa(entrada, TIPOS[tipo][3])
    tmp = _temporario(saida)
    try:
        with zipfile.ZipFile(entrada) as zin:
            _verificar_zip(zin)
            partes = _rels_pacote(zin)
            nomes = zin.namelist()
            core = partes.get(_REL_CORE) or (
                "docProps/core.xml" if "docProps/core.xml" in nomes else None
            )
            app = partes.get(_REL_APP) or (
                "docProps/app.xml" if "docProps/app.xml" in nomes else None
            )
            remover = {n for n in nomes if _e_c2pa_zip(n)}
            for sufixo, padrao in ((_REL_CUSTOM, "docProps/custom.xml"), (_REL_MINIATURA, None)):
                alvo = partes.get(sufixo) or (padrao if padrao in nomes else None)
                if alvo:
                    remover.add(alvo)
            # Diretório META-INF/ que ficou vazio também sai.
            restos = {n for n in nomes if n not in remover}
            for n in list(restos):
                if n.endswith("/") and not any(o != n and o.startswith(n) for o in restos):
                    remover.add(n)
            with zipfile.ZipFile(tmp, "w") as zout:
                for info in zin.infolist():
                    nome = info.filename
                    if nome in remover:
                        continue
                    novo = zipfile.ZipInfo(nome, date_time=(1980, 1, 1, 0, 0, 0))
                    novo.compress_type = info.compress_type
                    novo.create_system = 0
                    novo.external_attr = 0o40755 << 16 if nome.endswith("/") else 0
                    if nome == core:
                        dados = _CORE_VAZIO
                    elif nome == app:
                        dados = _APP_VAZIO
                    elif nome == "_rels/.rels":
                        dados = _xml_sem(
                            _ler_parte(zin, nome), f"{{{_NS_REL}}}Relationship", "Target", remover
                        )
                    elif nome == "[Content_Types].xml":
                        dados = _xml_sem(
                            _ler_parte(zin, nome), f"{{{_NS_CT}}}Override", "PartName", remover
                        )
                    else:
                        with zin.open(info) as origem, zout.open(novo, "w") as destino:
                            shutil.copyfileobj(origem, destino, 1 << 20)
                        continue
                    zout.writestr(novo, dados)
        depois = _itens_office(tmp)
        with zipfile.ZipFile(tmp) as z:
            autoria = [p for p in _PARTES_AUTORIA if p in z.namelist()]
            if z.testzip() is not None:
                raise RuntimeError("Zip gerado está corrompido")
        _publicar_temporario(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)
    removidos, restantes = _diferenca(antes, depois, lambda k, v: False)
    c2pa_depois = any(k.startswith("c2pa:") for k in depois) or _leitor_c2pa(saida, TIPOS[tipo][3])
    removidos.append("datas internas do zip")
    avisos = []
    if autoria:
        avisos.append("Autores de comentários/revisões não alterados: " + ", ".join(autoria))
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


def limpar_arquivo(entrada, saida, *, recodificar=False, remover_sei=True, timeout=3600) -> dict:
    """Grava em ``saida`` (que não pode existir) a cópia limpa de ``entrada``.

    Retorna o relatório: tipo, removidos, restantes, avisos, c2pa_antes, c2pa_depois e
    ``ok`` (nada de origem sobrou na releitura do arquivo gerado).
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
        )
    if familia == "pdf":
        return _limpar_pdf(entrada, saida)
    return _limpar_office(entrada, saida, tipo)


__all__ = [
    "TIPOS_SUPORTADOS",
    "FerramentaAusente",
    "detectar_tipo",
    "inspecionar",
    "limpar_arquivo",
    "sondar",
    "tem_c2pa",
]
