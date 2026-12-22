"""Limpeza de metadados e C2PA em vídeo, áudio, PDF e Office com arquivos sintéticos."""

import datetime
import io
import json
import shutil
import subprocess
import zipfile

import pytest

from semrastro import cli_meta, outros_formatos
from semrastro.outros_formatos import (
    FerramentaAusente,
    detectar_tipo,
    inspecionar,
    limpar_arquivo,
    tem_c2pa,
)

TEM_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
precisa_ffmpeg = pytest.mark.skipif(not TEM_FFMPEG, reason="ffmpeg/ffprobe ausentes")

AI = "Made with AI"


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def _probe(caminho):
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            "-of",
            "json",
            str(caminho),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


def _hashes(caminho):
    """Hash de cada fluxo (pacotes): igual antes e depois prova que não houve recodificação."""
    res = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(caminho), "-map", "0", "-c", "copy"]
        + ["-f", "streamhash", "-hash", "md5", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.splitlines()


def _todas_etiquetas(sonda):
    tags = dict(sonda.get("format", {}).get("tags", {}))
    for s in sonda.get("streams", []):
        tags.update(s.get("tags", {}))
    return {k.lower(): v for k, v in tags.items()}


VIDEO = ["-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-f", "lavfi", "-i", "sine=f=440"]
META = ["-metadata", "title=Video gerado", "-metadata", f"comment={AI}"]


@pytest.fixture(scope="module")
def midia(tmp_path_factory):
    if not TEM_FFMPEG:
        pytest.skip("ffmpeg/ffprobe ausentes")
    d = tmp_path_factory.mktemp("midia")
    _ffmpeg(*VIDEO, "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", *META,
            "-metadata:s:v:0", "handler_name=Gerador IA", d / "v.mp4")  # fmt: skip
    _ffmpeg(*VIDEO, "-t", "1", "-c:v", "libvpx-vp9", "-c:a", "libopus", *META, d / "v.webm")
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "1", "-c:v", "libx264",
            "-timecode", "00:00:00:00", *META, d / "v.mov")  # fmt: skip
    (d / "cap.txt").write_text(
        ";FFMETADATA1\ntitle=Global\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\n"
        "title=Capitulo IA\n",
        encoding="utf-8",
    )
    (d / "anexo.txt").write_text("fonte secreta", encoding="utf-8")
    _ffmpeg(*VIDEO, "-i", d / "cap.txt", "-t", "1", "-map", "0", "-map", "1", "-map_chapters",
            "2", "-c:v", "libx264", "-c:a", "aac", *META, "-attach", d / "anexo.txt",
            "-metadata:s:t", "mimetype=text/plain", d / "v.mkv")  # fmt: skip
    seno = ["-f", "lavfi", "-i", "sine=f=440", "-t", "1"]
    for ext in ("mp3", "wav", "flac", "ogg", "m4a"):
        _ffmpeg(*seno, *META, "-metadata", "artist=Suno", d / f"a.{ext}")
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=32x32:rate=1", "-frames:v", "1", d / "capa.png")
    _ffmpeg("-f", "lavfi", "-i", "sine=f=440", "-i", d / "capa.png", "-t", "1", "-map", "0",
            "-map", "1", "-c:v", "png", "-disposition:v", "attached_pic", *META,
            d / "capa.mp3")  # fmt: skip
    return d


# ---------------------------------------------------------------- detecção


@precisa_ffmpeg
@pytest.mark.parametrize(
    ("nome", "tipo"),
    [
        ("v.mp4", "mp4"),
        ("v.webm", "webm"),
        ("v.mov", "mov"),
        ("v.mkv", "mkv"),
        ("a.mp3", "mp3"),
        ("a.wav", "wav"),
        ("a.flac", "flac"),
        ("a.ogg", "ogg"),
        ("a.m4a", "m4a"),
    ],
)
def test_detecta_midia_pelo_conteudo(midia, tmp_path, nome, tipo):
    assert detectar_tipo(midia / nome) == tipo
    disfarcado = tmp_path / "arquivo.bin"
    shutil.copy(midia / nome, disfarcado)
    assert detectar_tipo(disfarcado) == tipo


def test_detecta_nao_suportado(tmp_path):
    (tmp_path / "t.txt").write_text("texto qualquer, sem formato de mídia", encoding="utf-8")
    (tmp_path / "z.zip").write_bytes(_zip({"a.txt": b"oi"}))
    assert detectar_tipo(tmp_path / "t.txt") is None
    assert detectar_tipo(tmp_path / "z.zip") is None
    with pytest.raises(ValueError, match="não suportado"):
        limpar_arquivo(tmp_path / "t.txt", tmp_path / "saida.txt")


# ---------------------------------------------------------------- mídia


@precisa_ffmpeg
def test_mp4_remux_remove_metadados_sem_recodificar(midia, tmp_path):
    saida = tmp_path / "v.mp4"
    r = limpar_arquivo(midia / "v.mp4", saida, remover_sei=False)
    assert r["ok"] and r["restantes"] == [] and r["tipo"] == "mp4"
    assert any("comment" in x for x in r["removidos"])
    tags = _todas_etiquetas(_probe(saida))
    assert "title" not in tags and "comment" not in tags
    assert AI not in json.dumps(tags) and "Gerador IA" not in json.dumps(tags)
    assert not any(str(v).startswith("Lavf6") for v in tags.values())
    assert _hashes(saida) == _hashes(midia / "v.mp4")  # mesmos pacotes: sem recodificação


@precisa_ffmpeg
def test_mp4_remove_sei_do_codificador(midia, tmp_path):
    assert b"x264 - core" in (midia / "v.mp4").read_bytes()
    r = limpar_arquivo(midia / "v.mp4", tmp_path / "v.mp4")
    assert r["ok"]
    assert any(x.startswith("SEI") for x in r["removidos"])
    assert b"x264 - core" not in (tmp_path / "v.mp4").read_bytes()
    sonda = _probe(tmp_path / "v.mp4")
    assert [s["codec_name"] for s in sonda["streams"]] == ["h264", "aac"]


@precisa_ffmpeg
def test_mov_remove_trilha_de_timecode(midia, tmp_path):
    antes = _probe(midia / "v.mov")
    assert any(s["codec_type"] == "data" for s in antes["streams"])
    r = limpar_arquivo(midia / "v.mov", tmp_path / "v.mov")
    assert r["ok"], r
    depois = _probe(tmp_path / "v.mov")
    assert [s["codec_type"] for s in depois["streams"]] == ["video"]
    assert "timecode" not in _todas_etiquetas(depois)


@precisa_ffmpeg
def test_mkv_remove_capitulos_e_anexos(midia, tmp_path):
    antes = _probe(midia / "v.mkv")
    assert antes["chapters"] and any(s["codec_type"] == "attachment" for s in antes["streams"])
    r = limpar_arquivo(midia / "v.mkv", tmp_path / "v.mkv")
    assert r["ok"], r
    depois = _probe(tmp_path / "v.mkv")
    assert depois["chapters"] == []
    assert {s["codec_type"] for s in depois["streams"]} == {"video", "audio"}
    assert any(x.startswith("capitulo") for x in r["removidos"])
    assert b"fonte secreta" not in (tmp_path / "v.mkv").read_bytes()


@precisa_ffmpeg
def test_webm(midia, tmp_path):
    r = limpar_arquivo(midia / "v.webm", tmp_path / "v.webm")
    assert r["ok"], r
    assert AI not in json.dumps(_todas_etiquetas(_probe(tmp_path / "v.webm")))


@precisa_ffmpeg
@pytest.mark.parametrize("ext", ["mp3", "wav", "flac", "ogg", "m4a"])
def test_audio_sem_metadados(midia, tmp_path, ext):
    saida = tmp_path / f"a.{ext}"
    r = limpar_arquivo(midia / f"a.{ext}", saida)
    assert r["ok"] and r["restantes"] == [], r
    tags = _todas_etiquetas(_probe(saida))
    assert "artist" not in tags and "title" not in tags
    assert b"Suno" not in saida.read_bytes() and AI.encode() not in saida.read_bytes()


@precisa_ffmpeg
def test_mp3_remove_capa(midia, tmp_path):
    r = limpar_arquivo(midia / "capa.mp3", tmp_path / "capa.mp3")
    assert r["ok"], r
    assert [s["codec_type"] for s in _probe(tmp_path / "capa.mp3")["streams"]] == ["audio"]
    assert any("video(" in x for x in r["removidos"])


@precisa_ffmpeg
@pytest.mark.parametrize("nome", ["v.mp4", "v.webm"])
def test_recodificar(midia, tmp_path, nome):
    r = limpar_arquivo(midia / nome, tmp_path / nome, recodificar=True)
    assert r["ok"] and r["modo"] == "recodificado", r
    assert _hashes(tmp_path / nome) != _hashes(midia / nome)


@precisa_ffmpeg
def test_inspecionar_nao_altera(midia):
    antes = (midia / "a.mp3").read_bytes()
    info = inspecionar(midia / "a.mp3")
    assert info["tipo"] == "mp3" and info["c2pa"] is False
    assert info["itens"]["formato:artist"] == "Suno"
    assert (midia / "a.mp3").read_bytes() == antes


def test_ffmpeg_ausente(tmp_path, monkeypatch):
    falso = tmp_path / "falso.mp4"
    falso.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64)
    monkeypatch.setattr(outros_formatos.shutil, "which", lambda nome: None)
    with pytest.raises(FerramentaAusente, match="ffmpeg|ffprobe"):
        limpar_arquivo(falso, tmp_path / "saida.mp4")
    assert not (tmp_path / "saida.mp4").exists()


@precisa_ffmpeg
def test_midia_corrompida_nao_deixa_lixo(tmp_path):
    falso = tmp_path / "e" / "falso.mp4"
    falso.parent.mkdir()
    falso.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x13" * 200)
    saida = tmp_path / "s"
    saida.mkdir()
    with pytest.raises((ValueError, RuntimeError)):
        limpar_arquivo(falso, saida / "falso.mp4")
    assert list(saida.iterdir()) == []


def test_nao_sobrescreve(tmp_path):
    (tmp_path / "a.docx").write_bytes(_docx())
    (tmp_path / "b.docx").write_bytes(b"existente")
    with pytest.raises(FileExistsError):
        limpar_arquivo(tmp_path / "a.docx", tmp_path / "b.docx")
    assert (tmp_path / "b.docx").read_bytes() == b"existente"


# ---------------------------------------------------------------- PDF

XMP = (
    b'<?xpacket begin=""?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
    b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
    b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreatorTool="Gerador IA"/>'
    b'</rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
)


def _pdf_sujo(caminho):
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import DictionaryObject, NameObject, StreamObject

    w = pypdf.PdfWriter()
    w.add_blank_page(200, 100)
    w.add_blank_page(200, 100)
    w.add_metadata({"/Author": "Fulano", "/Creator": "Gerador IA", "/Producer": "Gerador IA"})
    xmp = StreamObject()
    xmp.set_data(XMP)
    xmp.update({NameObject("/Type"): NameObject("/Metadata")})
    ref = w._add_object(xmp)
    w.root_object[NameObject("/Metadata")] = ref
    pagina = w.pages[0]
    pagina[NameObject("/Metadata")] = ref
    pagina[NameObject("/PieceInfo")] = DictionaryObject(
        {NameObject("/Illustrator"): DictionaryObject()}
    )
    w.add_attachment("dados.txt", b"anexo legitimo")
    w.write(str(caminho))


def test_pdf_remove_info_xmp_e_pieceinfo(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    _pdf_sujo(tmp_path / "e.pdf")
    assert detectar_tipo(tmp_path / "e.pdf") == "pdf"
    r = limpar_arquivo(tmp_path / "e.pdf", tmp_path / "s.pdf")
    assert r["ok"] and r["restantes"] == [], r
    assert {"info:Author=Fulano", "xmp=2 fluxo(s) /Metadata"} <= set(r["removidos"])
    leitor = pypdf.PdfReader(str(tmp_path / "s.pdf"))
    assert leitor.metadata is None or not dict(leitor.metadata)
    assert len(leitor.pages) == 2
    assert "/Metadata" not in leitor.trailer["/Root"]
    assert "/PieceInfo" not in leitor.pages[0]
    dados = (tmp_path / "s.pdf").read_bytes()
    assert b"xmpmeta" not in dados and b"Fulano" not in dados and b"Gerador IA" not in dados
    assert leitor.attachments["dados.txt"] == [b"anexo legitimo"]
    assert r["avisos"] and "anexado" in r["avisos"][0]


def test_pdf_protegido_e_recusado(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    w = pypdf.PdfWriter()
    w.add_blank_page(10, 10)
    w.encrypt("senha-teste")
    w.write(str(tmp_path / "e.pdf"))
    with pytest.raises(ValueError, match="senha"):
        limpar_arquivo(tmp_path / "e.pdf", tmp_path / "s.pdf")


def test_pdf_sem_pypdf(tmp_path, monkeypatch):
    _pdf_sujo(tmp_path / "e.pdf")

    def falhar():
        raise FerramentaAusente("Limpar PDF requer a biblioteca opcional pypdf")

    monkeypatch.setattr(outros_formatos, "_pypdf", falhar)
    with pytest.raises(FerramentaAusente, match="pypdf"):
        limpar_arquivo(tmp_path / "e.pdf", tmp_path / "s.pdf")


# ---------------------------------------------------------------- Office

CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OD = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PK = "http://schemas.openxmlformats.org/package/2006/relationships"


def _zip(partes):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dados in partes.items():
            z.writestr(zipfile.ZipInfo(nome, (2025, 5, 4, 3, 2, 0)), dados)
        z.comment = b"gerado por ferramenta IA"
    return buf.getvalue()


def _docx(principal="word/document.xml", extra=None):
    tipos = (
        f'<?xml version="1.0"?><Types xmlns="{CT}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        f'<Override PartName="/{principal}" ContentType="application/xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-'
        'package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.extended-properties+xml"/>'
        '<Override PartName="/docProps/custom.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.custom-properties+xml"/></Types>'
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{REL}">'
        f'<Relationship Id="rId1" Type="{OD}/officeDocument" Target="{principal}"/>'
        f'<Relationship Id="rId2" Type="{PK}/metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        f'<Relationship Id="rId3" Type="{OD}/extended-properties" Target="docProps/app.xml"/>'
        f'<Relationship Id="rId4" Type="{OD}/custom-properties" Target="docProps/custom.xml"/>'
        f'<Relationship Id="rId5" Type="{PK}/metadata/thumbnail" '
        'Target="docProps/thumbnail.jpeg"/></Relationships>'
    )
    core = (
        '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/'
        'package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:creator>Fulano de Tal</dc:creator><cp:lastModifiedBy>Ciclano</cp:lastModifiedBy>"
        '<dcterms:created xsi:type="dcterms:W3CDTF">2025-05-04T03:02:00Z</dcterms:created>'
        "<dc:description>Escrito com IA</dc:description></cp:coreProperties>"
    )
    app = (
        '<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/'
        'officeDocument/2006/extended-properties"><Application>Microsoft Office Word'
        "</Application><Company>Empresa Secreta</Company><AppVersion>16.0000</AppVersion>"
        "</Properties>"
    )
    custom = (
        '<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/'
        'officeDocument/2006/custom-properties"><property name="Gerador">Copiloto</property>'
        "</Properties>"
    )
    partes = {
        "[Content_Types].xml": tipos,
        "_rels/.rels": rels,
        principal: '<?xml version="1.0"?><documento>Conteudo preservado</documento>',
        "docProps/core.xml": core,
        "docProps/app.xml": app,
        "docProps/custom.xml": custom,
        "docProps/thumbnail.jpeg": b"\xff\xd8\xff\xe0miniatura-com-exif",
        "word/comments.xml": "<comentarios autor='Revisor'/>",
        **(extra or {}),
    }
    return _zip(partes)


@pytest.mark.parametrize(
    ("principal", "tipo"),
    [
        ("word/document.xml", "docx"),
        ("xl/workbook.xml", "xlsx"),
        ("ppt/presentation.xml", "pptx"),
    ],
)
def test_office_zera_propriedades(tmp_path, principal, tipo):
    entrada = tmp_path / "e.bin"
    entrada.write_bytes(_docx(principal))
    assert detectar_tipo(entrada) == tipo
    saida = tmp_path / f"s.{tipo}"
    r = limpar_arquivo(entrada, saida)
    assert r["ok"] and r["restantes"] == [], r
    removidos = set(r["removidos"])
    assert "core:creator=Fulano de Tal" in removidos
    assert "app:Application=Microsoft Office Word" in removidos
    assert {"docProps/custom.xml", "miniatura:docProps/thumbnail.jpeg"} <= removidos
    dados = saida.read_bytes()
    for segredo in (b"Fulano", b"Ciclano", b"Empresa Secreta", b"Copiloto", b"Microsoft"):
        assert segredo not in dados
    with zipfile.ZipFile(saida) as z:
        nomes = z.namelist()
        assert "docProps/custom.xml" not in nomes and "docProps/thumbnail.jpeg" not in nomes
        assert (
            z.read(principal) == b'<?xml version="1.0"?><documento>Conteudo preservado</documento>'
        )
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist())
        assert z.comment == b""
        rels = z.read("_rels/.rels").decode()
        assert "custom.xml" not in rels and "thumbnail" not in rels and principal in rels
        assert "custom.xml" not in z.read("[Content_Types].xml").decode()
    assert "Autores de comentários" in r["avisos"][0]


def test_office_core_e_app_sem_propriedades_na_releitura(tmp_path):
    (tmp_path / "e.docx").write_bytes(_docx())
    limpar_arquivo(tmp_path / "e.docx", tmp_path / "s.docx")
    info = inspecionar(tmp_path / "s.docx")
    assert info == {"tipo": "docx", "familia": "office", "itens": {}, "c2pa": False}


def test_office_criptografado_ou_bomba_recusado(tmp_path, monkeypatch):
    (tmp_path / "e.docx").write_bytes(_docx())
    monkeypatch.setattr(outros_formatos, "MAX_DESCOMPACTADO_ZIP", 100)
    with pytest.raises(ValueError, match="grande demais"):
        limpar_arquivo(tmp_path / "e.docx", tmp_path / "s.docx")
    assert not (tmp_path / "s.docx").exists()


# ---------------------------------------------------------------- C2PA de verdade


@pytest.fixture(scope="module")
def assinante():
    c2pa = pytest.importorskip("c2pa")
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    agora = datetime.datetime.now(datetime.timezone.utc)

    def nome(cn):
        return x509.Name(
            [
                x509.NameAttribute(NameOID.COMMON_NAME, cn),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Teste Sem-Rastro"),
            ]
        )

    def uso(**ativos):
        campos = (
            "digital_signature content_commitment key_encipherment data_encipherment "
            "key_agreement key_cert_sign crl_sign encipher_only decipher_only"
        ).split()
        return x509.KeyUsage(**{c: ativos.get(c, False) for c in campos})

    def certificado(sujeito, emissor, chave_pub, chave_emissor, ca):
        b = (
            x509.CertificateBuilder()
            .subject_name(sujeito)
            .issuer_name(emissor)
            .public_key(chave_pub)
            .serial_number(x509.random_serial_number())
            .not_valid_before(agora - datetime.timedelta(days=1))
            .not_valid_after(agora + datetime.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        )
        if ca:
            b = b.add_extension(uso(key_cert_sign=True, crl_sign=True), critical=True)
            b = b.add_extension(
                x509.SubjectKeyIdentifier.from_public_key(chave_pub), critical=False
            )
        else:
            b = b.add_extension(uso(digital_signature=True), critical=True)
            b = b.add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False
            )
            b = b.add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(chave_emissor.public_key()),
                critical=False,
            )
        return b.sign(chave_emissor, hashes.SHA256())

    chave_ca = ec.generate_private_key(ec.SECP256R1())
    ca = certificado(nome("CA"), nome("CA"), chave_ca.public_key(), chave_ca, True)
    chave = ec.generate_private_key(ec.SECP256R1())
    folha = certificado(nome("Assinante"), ca.subject, chave.public_key(), chave_ca, False)
    cadeia = folha.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(
        serialization.Encoding.PEM
    )
    privada = chave.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    try:
        signer = c2pa.Signer.from_info(
            c2pa.C2paSignerInfo(c2pa.C2paSigningAlg.ES256, cadeia, privada, None)
        )
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"c2pa não aceitou o certificado de teste: {exc}")
    manifesto = {
        "claim_generator_info": [{"name": "teste-sem-rastro", "version": "1"}],
        "assertions": [
            {
                "label": "c2pa.actions",
                "data": {
                    "actions": [
                        {
                            "action": "c2pa.created",
                            "digitalSourceType": "http://cv.iptc.org/newscodes/"
                            "digitalsourcetype/trainedAlgorithmicMedia",
                        }
                    ]
                },
            }
        ],
    }

    def assinar(origem, destino, mime):
        saida = io.BytesIO()
        with open(origem, "rb") as f:
            c2pa.Builder(manifesto).sign(signer, mime, f, saida)
        destino.write_bytes(saida.getvalue())
        with c2pa.Reader(mime, io.BytesIO(saida.getvalue())) as leitor:
            assert "trainedAlgorithmicMedia" in leitor.json()

    return assinar


def _sem_manifesto(caminho, mime):
    import c2pa

    with pytest.raises(c2pa.C2paError.ManifestNotFound), open(caminho, "rb") as f:
        c2pa.Reader(mime, f)


@precisa_ffmpeg
@pytest.mark.parametrize(
    ("nome", "mime"),
    [
        ("v.mp4", "video/mp4"),
        ("a.mp3", "audio/mpeg"),
        ("a.wav", "audio/wav"),
        ("a.flac", "audio/flac"),
        ("a.m4a", "audio/mp4"),
    ],
)
def test_c2pa_em_midia_some_no_remux(midia, assinante, tmp_path, nome, mime):
    assinado = tmp_path / f"c2pa-{nome}"
    assinante(midia / nome, assinado, mime)
    assert tem_c2pa(assinado)
    r = limpar_arquivo(assinado, tmp_path / nome)
    assert r["c2pa_antes"] and not r["c2pa_depois"] and r["ok"], r
    assert "C2PA (manifesto JUMBF)" in r["removidos"]
    _sem_manifesto(tmp_path / nome, mime)


def test_c2pa_em_pdf(assinante, tmp_path):
    _pdf_sujo(tmp_path / "e.pdf")
    assinante(tmp_path / "e.pdf", tmp_path / "c.pdf", "application/pdf")
    assert tem_c2pa(tmp_path / "c.pdf")
    r = limpar_arquivo(tmp_path / "c.pdf", tmp_path / "s.pdf")
    assert r["c2pa_antes"] and not r["c2pa_depois"] and r["ok"], r
    _sem_manifesto(tmp_path / "s.pdf", "application/pdf")
    assert b"jumb" not in (tmp_path / "s.pdf").read_bytes()


def test_c2pa_em_docx(assinante, tmp_path):
    (tmp_path / "e.docx").write_bytes(_docx())
    assinante(tmp_path / "e.docx", tmp_path / "c.docx", "docx")
    r = limpar_arquivo(tmp_path / "c.docx", tmp_path / "s.docx")
    assert r["c2pa_antes"] and not r["c2pa_depois"] and r["ok"], r
    assert any(x.startswith("c2pa:META-INF/") for x in r["removidos"])
    with zipfile.ZipFile(tmp_path / "s.docx") as z:
        assert not any(n.startswith("META-INF") for n in z.namelist())
    _sem_manifesto(tmp_path / "s.docx", "docx")


# ---------------------------------------------------------------- CLI


def test_cli_lote(tmp_path, capsys):
    entrada = tmp_path / "entrada"
    (entrada / "sub").mkdir(parents=True)
    (entrada / "doc.docx").write_bytes(_docx())
    (entrada / "sub" / "planilha.xlsx").write_bytes(_docx("xl/workbook.xml"))
    (entrada / "leia.txt").write_text("não é suportado", encoding="utf-8")
    saida = tmp_path / "saida"
    assert cli_meta.main([str(entrada), str(saida)]) == 0
    assert (saida / "doc.docx").is_file() and (saida / "sub" / "planilha.xlsx").is_file()
    assert not (saida / "leia.txt").exists()
    rel = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
    assert rel["resumo"] == {"total": 2, "ok": 2, "com_restos": 0, "erros": 0, "ignorados": 1}
    assert rel["ignorados"] == ["leia.txt"]
    assert rel["arquivos"]["sub/planilha.xlsx"]["tipo"] == "xlsx"
    assert str(tmp_path) not in json.dumps(rel)  # só caminhos relativos no relatório
    out = capsys.readouterr().out
    assert "OK     doc.docx [docx]" in out and "IGNORADO leia.txt" in out


def test_cli_arquivo_unico_e_erros(tmp_path, capsys):
    (tmp_path / "doc.docx").write_bytes(_docx())
    assert cli_meta.main([str(tmp_path / "doc.docx"), str(tmp_path / "s")]) == 0
    assert sorted(p.name for p in (tmp_path / "s").iterdir()) == ["doc.docx", "relatorio.json"]
    # Saída não vazia, saída dentro da entrada e formato não suportado: código 2.
    assert cli_meta.main([str(tmp_path / "doc.docx"), str(tmp_path / "s")]) == 2
    assert cli_meta.main([str(tmp_path), str(tmp_path / "dentro")]) == 2
    (tmp_path / "x.txt").write_text("oi", encoding="utf-8")
    assert cli_meta.main([str(tmp_path / "x.txt"), str(tmp_path / "s2")]) == 2
    assert not (tmp_path / "s2").exists()
    assert "Erro:" in capsys.readouterr().err


def test_cli_falha_em_um_arquivo_nao_para_lote(tmp_path, monkeypatch):
    entrada = tmp_path / "e"
    entrada.mkdir()
    (entrada / "a.docx").write_bytes(_docx())
    (entrada / "b.docx").write_bytes(_docx())
    original = cli_meta.limpar_arquivo

    def talvez_falhar(origem, destino, **kw):
        if origem.name == "a.docx":
            raise RuntimeError("falha simulada")
        return original(origem, destino, **kw)

    monkeypatch.setattr(cli_meta, "limpar_arquivo", talvez_falhar)
    assert cli_meta.main([str(entrada), str(tmp_path / "s")]) == 1
    rel = json.loads((tmp_path / "s" / "relatorio.json").read_text(encoding="utf-8"))
    assert rel["resumo"]["erros"] == 1 and rel["resumo"]["ok"] == 1
    assert "falha simulada" in rel["arquivos"]["a.docx"]["erro"]


# ---------------------------------------------------------------- revisão


def _ftyp(marca, *compativeis):
    caixa = marca + b"\x00\x00\x00\x00" + b"".join(compativeis)
    return (8 + len(caixa)).to_bytes(4, "big") + b"ftyp" + caixa + b"\x00" * 64


@pytest.mark.parametrize(
    "cabecalho",
    [
        _ftyp(b"heic", b"mif1", b"heic"),
        _ftyp(b"avif", b"avif", b"mif1", b"miaf"),
        _ftyp(b"mif1", b"mif1", b"heic"),
        _ftyp(b"msf1", b"msf1", b"hevc"),
        _ftyp(b"crx ", b"crx ", b"isom"),
    ],
    ids=["heic", "avif", "heif-mif1", "heif-sequencia", "cr3"],
)
def test_imagens_isobmff_nao_viram_video(tmp_path, cabecalho):
    """HEIC/AVIF/CR3 têm ``ftyp`` como o MP4, mas são fotos: o comando as ignora."""
    (tmp_path / "foto.heic").write_bytes(cabecalho)
    assert detectar_tipo(tmp_path / "foto.heic") is None


def test_mp4_com_marcas_comuns_continua_video(tmp_path):
    for marca, tipo in ((b"isom", "mp4"), (b"mp42", "mp4"), (b"qt  ", "mov"), (b"M4A ", "m4a")):
        (tmp_path / "v").write_bytes(_ftyp(marca, b"isom", b"iso2", b"mp41"))
        assert detectar_tipo(tmp_path / "v") == tipo


def test_cli_ignora_fotos_heif_e_avif(tmp_path):
    entrada = tmp_path / "e"
    entrada.mkdir()
    (entrada / "foto.heic").write_bytes(_ftyp(b"heic", b"mif1", b"heic"))
    (entrada / "foto.avif").write_bytes(_ftyp(b"avif", b"avif", b"mif1"))
    (entrada / "doc.docx").write_bytes(_docx())
    assert cli_meta.main([str(entrada), str(tmp_path / "s")]) == 0
    rel = json.loads((tmp_path / "s" / "relatorio.json").read_text(encoding="utf-8"))
    assert sorted(rel["ignorados"]) == ["foto.avif", "foto.heic"]
    assert not (tmp_path / "s" / "foto.avif").exists()


@precisa_ffmpeg
def test_cli_erro_de_midia_sem_caminho_absoluto(tmp_path):
    entrada = tmp_path / "pasta-secreta"
    entrada.mkdir()
    (entrada / "quebrado.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x13" * 200)
    assert cli_meta.main([str(entrada), str(tmp_path / "s")]) == 1
    texto = (tmp_path / "s" / "relatorio.json").read_text(encoding="utf-8")
    assert "quebrado.mp4" in texto
    assert str(tmp_path) not in texto and "pasta-secreta" not in texto


def test_publica_sem_link_fisico(tmp_path, monkeypatch):
    """Em FAT/exFAT o os.link falha: a saída sai por cópia exclusiva, sem sobrescrever."""

    def sem_link(*_a, **_k):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(outros_formatos.os, "link", sem_link)
    (tmp_path / "e.docx").write_bytes(_docx())
    r = limpar_arquivo(tmp_path / "e.docx", tmp_path / "s.docx")
    assert r["ok"]
    assert detectar_tipo(tmp_path / "s.docx") == "docx"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".semrastro-")] == []
    tmp = tmp_path / "t"
    tmp.write_bytes(b"novo")
    (tmp_path / "existe").write_bytes(b"antigo")
    with pytest.raises(FileExistsError):
        outros_formatos._publicar_temporario(tmp, tmp_path / "existe")
    assert (tmp_path / "existe").read_bytes() == b"antigo"


def test_inspecionar_office_respeita_limite_do_zip(tmp_path, monkeypatch):
    (tmp_path / "e.docx").write_bytes(_docx())
    monkeypatch.setattr(outros_formatos, "MAX_DESCOMPACTADO_ZIP", 100)
    with pytest.raises(ValueError, match="grande demais"):
        inspecionar(tmp_path / "e.docx")
