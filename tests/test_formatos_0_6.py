"""Rastros dentro do conteúdo: revisões, comentários, imagens embutidas, legendas e etiquetas."""

import io
import json
import shutil
import subprocess
import zipfile

import pytest
from PIL import Image

from semrastro import cli_meta, outros_formatos
from semrastro.outros_formatos import inspecionar, limpar_arquivo

TEM_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
precisa_ffmpeg = pytest.mark.skipif(not TEM_FFMPEG, reason="ffmpeg/ffprobe ausentes")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OD = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
X15AC = "http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac"


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def _fluxos(caminho):
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(caminho)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return [s["codec_type"] for s in json.loads(res.stdout)["streams"]]


def _jpeg_com_exif():
    im = Image.linear_gradient("L").resize((48, 32)).convert("RGB")
    exif = Image.Exif()
    exif[0x010F] = "FabricanteSecreto"
    exif[0x0131] = "GeradorIA"
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif, quality=90)
    return buf.getvalue()


def _png_com_texto():
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("parameters", "prompt secreto, steps: 20")
    buf = io.BytesIO()
    Image.linear_gradient("L").resize((32, 32)).save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def _relacoes(*itens):
    corpo = "".join(
        f'<Relationship Id="{i}" Type="{OD}/{t}" Target="{a}"'
        + (' TargetMode="External"' if ext else "")
        + "/>"
        for i, t, a, ext in itens
    )
    return f'<?xml version="1.0"?><Relationships xmlns="{REL}">{corpo}</Relationships>'


def _pacote(caminho, principal, partes):
    base = {
        "[Content_Types].xml": f'<?xml version="1.0"?><Types xmlns="{CT}">'
        '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "_rels/.rels": _relacoes(("rId1", "officeDocument", principal, False)),
    }
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dados in (base | partes).items():
            z.writestr(nome, dados)
    return caminho


DOCUMENTO = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}" xmlns:mc="{MC}" xmlns:w14="{W14}" mc:Ignorable="w14"><w:body>
<w:p w:rsidR="00AB12CD"><w:r><w:t>Texto fixo. </w:t></w:r>
<w:ins w:id="1" w:author="Maria Autora" w:date="2026-01-01T00:00:00Z"><w:r><w:t>Inserido.</w:t></w:r></w:ins>
<w:del w:id="2" w:author="Maria Autora" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>Frase apagada</w:delText></w:r></w:del>
<w:commentRangeStart w:id="0"/><w:r><w:t>Comentado.</w:t></w:r><w:commentRangeEnd w:id="0"/>
<w:r><w:commentReference w:id="0"/></w:r></w:p></w:body></w:document>"""  # noqa: E501


@pytest.fixture
def docx(tmp_path):
    return _pacote(
        tmp_path / "e.docx",
        "word/document.xml",
        {
            "word/document.xml": DOCUMENTO,
            "word/_rels/document.xml.rels": _relacoes(
                ("rId1", "comments", "comments.xml", False),
                ("rId2", "image", "media/image1.jpeg", False),
                ("rId3", "customXml", "../customXml/item1.xml", False),
            ),
            "word/_rels/settings.xml.rels": _relacoes(
                ("rId1", "attachedTemplate", "file:///C:/Users/maria/modelo.dotx", True)
            ),
            "word/settings.xml": f'<w:settings xmlns:w="{W}" xmlns:r="{OD}">'
            '<w:attachedTemplate r:id="rId1"/><w:zoom w:percent="100"/>'
            '<w:rsids><w:rsidRoot w:val="00AB12CD"/></w:rsids></w:settings>',
            "word/comments.xml": f'<w:comments xmlns:w="{W}"><w:comment w:id="0" '
            'w:author="Joao Revisor"><w:p/></w:comment></w:comments>',
            "word/media/image1.jpeg": _jpeg_com_exif(),
            "word/media/image2.png": _png_com_texto(),
            "customXml/item1.xml": "<rotulo>Confidencial SharePoint</rotulo>",
        },
    )


def test_docx_aceita_revisoes_e_tira_comentarios_e_autores(docx, tmp_path):
    r = limpar_arquivo(docx, tmp_path / "s.docx")
    assert r["ok"], r
    with zipfile.ZipFile(tmp_path / "s.docx") as z:
        tudo = {n: z.read(n) for n in z.namelist()}
    junto = b"\n".join(tudo.values())
    for segredo in (
        b"Maria Autora", b"Joao Revisor", b"Frase apagada", b"00AB12CD", b"SharePoint",
        b"C:/Users", b"FabricanteSecreto", b"prompt secreto",
    ):  # fmt: skip
        assert segredo not in junto, segredo
    documento = tudo["word/document.xml"]
    for texto in (b"Texto fixo.", b"Inserido.", b"Comentado."):
        assert texto in documento
    # O Word recusa o arquivo se um prefixo citado em mc:Ignorable perder a declaração.
    assert b'mc:Ignorable="w14"' in documento and f'xmlns:w14="{W14}"'.encode() in documento
    assert b"percent" in tudo["word/settings.xml"]
    assert "word/comments.xml" not in tudo and "customXml/item1.xml" not in tudo
    # Nenhuma relação aponta para parte removida; a da imagem continua.
    relacoes = tudo["word/_rels/document.xml.rels"]
    assert b"comments" not in relacoes and b"customXml" not in relacoes
    assert b"media/image1.jpeg" in relacoes
    assert any("aceitas" in a for a in r["avisos"])


def test_docx_imagens_embutidas_mantem_os_pixels(docx, tmp_path):
    limpar_arquivo(docx, tmp_path / "s.docx")
    with zipfile.ZipFile(docx) as a, zipfile.ZipFile(tmp_path / "s.docx") as b:
        for nome in ("word/media/image1.jpeg", "word/media/image2.png"):
            antes, depois = (Image.open(io.BytesIO(z.read(nome))) for z in (a, b))
            assert antes.tobytes() == depois.tobytes() and not dict(depois.getexif())


def test_xlsx_sem_caminho_absoluto(tmp_path):
    entrada = _pacote(
        tmp_path / "e.xlsx",
        "xl/workbook.xml",
        {
            "xl/workbook.xml": '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
            f'2006/main" xmlns:mc="{MC}"><mc:AlternateContent><mc:Choice Requires="x15">'
            f'<x15ac:absPath xmlns:x15ac="{X15AC}" url="C:\\Users\\maria\\"/></mc:Choice>'
            '</mc:AlternateContent><sheets><sheet name="Plan1"/></sheets></workbook>'
        },
    )
    r = limpar_arquivo(entrada, tmp_path / "s.xlsx")
    assert r["ok"], r
    with zipfile.ZipFile(tmp_path / "s.xlsx") as z:
        livro = z.read("xl/workbook.xml")
    assert b"maria" not in livro and b"AlternateContent" not in livro and b"Plan1" in livro


@precisa_ffmpeg
def test_pptx_limpa_video_embutido(tmp_path):
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "1", "-c:v", "libx264",
            "-metadata", "comment=Feito pelo GeradorIA", tmp_path / "v.mp4")  # fmt: skip
    entrada = _pacote(
        tmp_path / "e.pptx",
        "ppt/presentation.xml",
        {
            "ppt/presentation.xml": "<p/>",
            "ppt/media/media1.mp4": (tmp_path / "v.mp4").read_bytes(),
        },
    )
    r = limpar_arquivo(entrada, tmp_path / "s.pptx")
    assert r["ok"], r
    with zipfile.ZipFile(tmp_path / "s.pptx") as z:
        video = z.read("ppt/media/media1.mp4")
    assert b"GeradorIA" not in video and b"x264 - core" not in video


def test_office_midia_que_nao_da_para_limpar_nao_e_ok(docx, tmp_path, monkeypatch):
    def falha(_dados):
        raise OSError("imagem recusada")

    monkeypatch.setattr(outros_formatos, "_limpar_imagem", falha)
    r = limpar_arquivo(docx, tmp_path / "s.docx")
    assert not r["ok"] and any("não limpa" in x for x in r["restantes"])


# ---------------------------------------------------------------- PDF


def test_pdf_anotacoes_javascript_e_exif_embutido(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import (
        ArrayObject,
        DictionaryObject,
        FloatObject,
        NameObject,
        NumberObject,
        StreamObject,
        TextStringObject,
    )

    n, t = NameObject, TextStringObject
    w = pypdf.PdfWriter()
    pagina = w.add_blank_page(200, 100)
    ret = ArrayObject(FloatObject(x) for x in (0, 0, 10, 10))
    nota = DictionaryObject({
        n("/Type"): n("/Annot"), n("/Subtype"): n("/Text"), n("/Rect"): ret,
        n("/T"): t("Maria Autora"), n("/M"): t("D:20260101"), n("/Contents"): t("Conteudo"),
    })  # fmt: skip
    campo = DictionaryObject({
        n("/Type"): n("/Annot"), n("/Subtype"): n("/Widget"), n("/Rect"): ret,
        n("/FT"): n("/Tx"), n("/T"): t("nome_do_campo"),
    })  # fmt: skip
    pagina[n("/Annots")] = ArrayObject([w._add_object(nota), w._add_object(campo)])
    pagina[n("/LastModified")] = t("D:20260102")
    jpeg = _jpeg_com_exif()
    imagem = StreamObject()
    imagem._data = jpeg
    imagem.update({
        n("/Type"): n("/XObject"), n("/Subtype"): n("/Image"), n("/Filter"): n("/DCTDecode"),
        n("/Width"): NumberObject(48), n("/Height"): NumberObject(32),
        n("/ColorSpace"): n("/DeviceRGB"), n("/BitsPerComponent"): NumberObject(8),
    })  # fmt: skip
    pagina[n("/Resources")] = DictionaryObject(
        {n("/XObject"): DictionaryObject({n("/Im0"): w._add_object(imagem)})}
    )
    w.root_object[n("/OpenAction")] = DictionaryObject(
        {n("/S"): n("/JavaScript"), n("/JS"): t("app.alert(1)")}
    )
    w.write(str(tmp_path / "e.pdf"))
    assert b"FabricanteSecreto" in (tmp_path / "e.pdf").read_bytes()

    r = limpar_arquivo(tmp_path / "e.pdf", tmp_path / "s.pdf")
    assert r["ok"], r
    dados = (tmp_path / "s.pdf").read_bytes()
    for segredo in (b"Maria Autora", b"20260101", b"20260102", b"FabricanteSecreto", b"alert"):
        assert segredo not in dados, segredo
    pagina = pypdf.PdfReader(str(tmp_path / "s.pdf")).pages[0]
    nota, campo = (a.get_object() for a in pagina["/Annots"])
    assert nota["/Contents"] == "Conteudo" and campo["/T"] == "nome_do_campo"
    embutida = pagina["/Resources"]["/XObject"]["/Im0"].get_object()._data
    assert Image.open(io.BytesIO(embutida)).tobytes() == Image.open(io.BytesIO(jpeg)).tobytes()


# ---------------------------------------------------------------- mídia


@precisa_ffmpeg
def test_mp3_tira_etiquetas_do_fim(tmp_path):
    _ffmpeg("-f", "lavfi", "-i", "sine=f=440", "-t", "1", tmp_path / "a.mp3")
    item = b"SunoSecreto"
    corpo = len(item).to_bytes(4, "little") + bytes(4) + b"Artist\0" + item
    rodape = (
        b"APETAGEX" + (2000).to_bytes(4, "little") + (len(corpo) + 32).to_bytes(4, "little")
        + (1).to_bytes(4, "little") + bytes(4) + bytes(8)
    )  # fmt: skip
    id3v1 = b"TAG" + b"TituloSecreto".ljust(125, b"\0")
    sujo = tmp_path / "sujo.mp3"
    sujo.write_bytes((tmp_path / "a.mp3").read_bytes() + corpo + rodape + id3v1)
    r = limpar_arquivo(sujo, tmp_path / "s.mp3")
    dados = (tmp_path / "s.mp3").read_bytes()
    assert r["ok"], r
    assert (
        b"SunoSecreto" not in dados and b"TituloSecreto" not in dados and b"APETAGEX" not in dados
    )
    assert sum("no fim do arquivo" in x for x in r["removidos"]) >= 2


@pytest.fixture
def com_legenda(tmp_path):
    if not TEM_FFMPEG:
        pytest.skip("ffmpeg/ffprobe ausentes")
    (tmp_path / "l.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nGPS(-46.52, -23.64, 12)\n", encoding="utf-8"
    )
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-i", tmp_path / "l.srt", "-t", "1",
            "-c:v", "libx264", "-c:s", "mov_text", tmp_path / "drone.mp4")  # fmt: skip
    return tmp_path / "drone.mp4"


def test_legenda_com_gps_sai_por_padrao(com_legenda, tmp_path):
    r = limpar_arquivo(com_legenda, tmp_path / "s.mp4")
    assert r["ok"] and _fluxos(tmp_path / "s.mp4") == ["video"], r
    assert b"GPS(" not in (tmp_path / "s.mp4").read_bytes()
    assert any("legenda" in a for a in r["avisos"])


def test_legenda_mantida_com_gps_nao_e_ok(com_legenda, tmp_path):
    r = limpar_arquivo(com_legenda, tmp_path / "s.mp4", manter_legendas=True)
    assert "subtitle" in _fluxos(tmp_path / "s.mp4")
    assert not r["ok"] and "assinatura:telemetria" in r["restantes"]


@precisa_ffmpeg
def test_hevc_sem_texto_do_x265(tmp_path):
    try:
        _ffmpeg("-f", "lavfi", "-i", "testsrc=size=128x96:rate=10", "-t", "1", "-c:v", "libx265",
                "-x265-params", "log-level=none", "-tag:v", "hvc1", tmp_path / "h.mp4")  # fmt: skip
    except subprocess.CalledProcessError:
        pytest.skip("ffmpeg sem libx265")
    assert b"x265 (build" in (tmp_path / "h.mp4").read_bytes()
    r = limpar_arquivo(tmp_path / "h.mp4", tmp_path / "s.mp4")
    assert r["ok"], r
    assert b"x265 (build" not in (tmp_path / "s.mp4").read_bytes()
    _ffmpeg("-i", tmp_path / "s.mp4", "-f", "null", "-")  # continua decodificando


# ---------------------------------------------------------------- CLI


def _relatorio(pasta):
    return json.loads((pasta / "relatorio.json").read_text(encoding="utf-8"))


def test_cli_relatorio_sem_conteudo_removido_por_padrao(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    w = pypdf.PdfWriter()
    w.add_blank_page(100, 100)
    w.add_metadata({"/Author": "Fulana Secreta"})
    w.write(str(tmp_path / "e.pdf"))
    assert inspecionar(tmp_path / "e.pdf")["itens"]["info:Author"] == "Fulana Secreta"
    assert cli_meta.main([str(tmp_path / "e.pdf"), str(tmp_path / "a")]) == 0
    texto = json.dumps(_relatorio(tmp_path / "a"), ensure_ascii=False)
    assert "Fulana" not in texto and "info:Author" in texto
    assert cli_meta.main([str(tmp_path / "e.pdf"), str(tmp_path / "b"), "--com-valores"]) == 0
    assert "Fulana Secreta" in json.dumps(_relatorio(tmp_path / "b"), ensure_ascii=False)


def test_cli_sai_com_1_quando_sobra_rastro(docx, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(outros_formatos, "_limpar_imagem", lambda d: (d, []))
    assert cli_meta.main([str(docx), str(tmp_path / "s")]) == 1
    assert "RESTOU" in capsys.readouterr().out
    assert _relatorio(tmp_path / "s")["resumo"]["com_restos"] == 1


def test_cli_escapa_controle_no_terminal(docx, tmp_path, capsys):
    pasta = tmp_path / "in"
    pasta.mkdir()
    shutil.copy(docx, pasta / "a\x1b[2Jb.docx")
    assert cli_meta.main([str(pasta), str(tmp_path / "s")]) == 0
    saida = capsys.readouterr().out
    assert "\x1b" not in saida and "\\x1b[2Jb.docx" in saida


def test_cli_troca_nomes_que_entregam_a_origem(docx, tmp_path):
    pasta = tmp_path / "in"
    (pasta / "Sora").mkdir(parents=True)
    for nome in ("ChatGPT resposta.docx", "contrato.docx", "Sora/ata.docx"):
        shutil.copy(docx, pasta / nome)
    assert cli_meta.main([str(pasta), str(tmp_path / "s")]) == 0
    gerados = {str(p.relative_to(tmp_path / "s")) for p in (tmp_path / "s").rglob("*.docx")}
    assert gerados == {"arquivo-0001.docx", "contrato.docx", "pasta-0001/ata.docx"}
    assert cli_meta.main([str(pasta), str(tmp_path / "n"), "--nomes-neutros"]) == 0
    gerados = {p.name for p in (tmp_path / "n").rglob("*.docx")}
    assert gerados == {f"arquivo-{i:04d}.docx" for i in (1, 2, 3)}


def test_nomear_nao_colide_com_nome_existente():
    nomes = cli_meta.nomear(["Gemini.pdf", "arquivo-0001.pdf"], "arquivo")
    assert len({str(n) for n in nomes}) == 2 and str(nomes[1]) == "arquivo-0001.pdf"


@pytest.mark.parametrize("nome", ["fluxograma.pdf", "professora.docx", "estudio.mp3"])
def test_palavra_comum_nao_e_indicio_de_ia(nome):
    assert cli_meta.nomear([nome], "arquivo")[0].name == nome
