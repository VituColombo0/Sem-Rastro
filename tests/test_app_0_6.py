"""O nome do arquivo também é rastro: CLI e app web não levam o nome de origem (0.6).

Geradores põem a origem no nome ("ChatGPT Image 12 de dez.png", "Gemini_Generated_Image_x.png").
A CLI troca esses nomes por imagem-0001.png etc. (ou todos, com --nomes-neutros), o app web
grava imagem-001.png e o ZIP das imagens não leva os relatórios com a proveniência original.
"""

import json
import re
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from semrastro import app, cli
from semrastro.pagina import HTML

# --- CLI ---------------------------------------------------------------------------


def _imagem(caminho, cor="red"):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    formato = "JPEG" if caminho.suffix.lower() in (".jpg", ".jpeg") else "PNG"
    Image.new("RGB", (16, 12), cor).save(caminho, formato)


def _rodar(monkeypatch, entrada, saida, *extra):
    argv = ["semrastro", str(entrada), str(saida), "--etapas", "metadados", *extra]
    monkeypatch.setattr(sys, "argv", argv)
    return cli.main()


def _arquivos(pasta):
    return sorted(
        str(p.relative_to(pasta)) for p in pasta.rglob("*") if p.is_file() and p.suffix == ".png"
    )


@pytest.mark.parametrize(
    "nome",
    [
        "ChatGPT Image 12 de dez. de 2025, 10_00_00.png",
        "Gemini_Generated_Image_abc123.JPG",
        "DALL·E 2024-05-01 12.00.00 - gato.webp",
        "dall-e-3_gato.png",
        "DALLE_gato.png",
        "Midjourney_gato.png",
        "Firefly gato.jpg",
        "ComfyUI_00001_.png",
        "sd_xl_base.png",
        "SDXL_00001.png",
        "Leonardo_Phoenix_gato.jpg",
        "Ideogram gato.png",
        "flux-dev-gato.png",
        "image_generated_by_ai.png",
        "nano-banana.png",
    ],
)
def test_indicio_de_ia_no_nome(nome):
    assert cli.indicio_ia(nome)


@pytest.mark.parametrize(
    "nome", ["foto.jpg", "ia.png", "imagens_ferias.png", "sdcard.png", "praia 2025.png", "a.png"]
)
def test_nome_comum_nao_e_indicio(nome):
    assert cli.indicio_ia(nome) is None


def test_nome_com_indicio_de_ia_vira_neutro(tmp_path, monkeypatch, capsys):
    entrada, saida = tmp_path / "ent", tmp_path / "sai"
    _imagem(entrada / "ChatGPT Image 12 de dez.png")
    _imagem(entrada / "Gemini_Generated_Image_x.JPG")
    _imagem(entrada / "foto.jpg")
    _imagem(entrada / "sub" / "ComfyUI_00001_.png")
    assert _rodar(monkeypatch, entrada, saida) == 0
    assert _arquivos(saida) == [
        "foto.jpg.png",  # nome comum é mantido (padrão)
        "imagem-0001.png",
        "imagem-0002.png",
        "sub/imagem-0003.png",
    ]
    for arquivo in _arquivos(saida):
        assert cli.indicio_ia(arquivo) is None, arquivo
    rel = json.loads((saida / "relatorio.json").read_text())
    assert rel["ChatGPT Image 12 de dez.png"]["saida"] == "imagem-0001.png"
    assert rel["Gemini_Generated_Image_x.JPG"]["saida"] == "imagem-0002.png"
    erro = capsys.readouterr().err
    assert "indício de gerador de IA" in erro and "'ChatGPT'" in erro and "'Gemini'" in erro
    assert "relatorio.json e resumo.json" in erro and "proveniência original" in erro


def test_nomes_neutros_renomeia_tudo_sem_subpastas(tmp_path, monkeypatch):
    entrada, saida = tmp_path / "ent", tmp_path / "sai"
    _imagem(entrada / "b.png")
    _imagem(entrada / "a.jpg")
    _imagem(entrada / "Viagem Gemini" / "c.png")
    assert _rodar(monkeypatch, entrada, saida, "--nomes-neutros") == 0
    assert _arquivos(saida) == ["imagem-0001.png", "imagem-0002.png", "imagem-0003.png"]
    assert not [p for p in saida.iterdir() if p.is_dir()]
    rel = json.loads((saida / "relatorio.json").read_text())
    # Ordem estável (a do lote ordenado): o relatório liga cada original ao neutro.
    assert {k: v["saida"] for k, v in rel.items()} == {
        "Viagem Gemini/c.png": "imagem-0001.png",
        "a.jpg": "imagem-0002.png",
        "b.png": "imagem-0003.png",
    }


def test_arquivo_unico_com_nomes_neutros(tmp_path, monkeypatch):
    f = tmp_path / "ent" / "praia.png"
    _imagem(f)
    assert _rodar(monkeypatch, f, tmp_path / "sai", "--nomes-neutros") == 0
    assert _arquivos(tmp_path / "sai") == ["imagem-0001.png"]


def test_nome_neutro_nao_colide_com_nome_mantido(tmp_path, monkeypatch):
    entrada, saida = tmp_path / "ent", tmp_path / "sai"
    _imagem(entrada / "ChatGPT.png", "red")
    _imagem(entrada / "imagem-0001.png", "blue")
    assert _rodar(monkeypatch, entrada, saida) == 0
    assert _arquivos(saida) == ["imagem-0001.png", "imagem-0002.png"]
    rel = json.loads((saida / "relatorio.json").read_text())
    assert rel["imagem-0001.png"]["saida"] == "imagem-0001.png"
    assert rel["ChatGPT.png"]["saida"] == "imagem-0002.png"
    with Image.open(saida / "imagem-0001.png") as img:
        assert img.convert("RGB").getpixel((0, 0)) == (0, 0, 255)


def test_pasta_com_indicio_de_ia_gera_aviso(tmp_path, monkeypatch, capsys):
    entrada, saida = tmp_path / "ent", tmp_path / "sai"
    _imagem(entrada / "Midjourney" / "a.png")
    _imagem(entrada / "Midjourney" / "b.png")
    assert _rodar(monkeypatch, entrada, saida) == 0
    erro = capsys.readouterr().err
    assert erro.count("a pasta 'Midjourney'") == 1 and "--nomes-neutros" in erro


def test_ajuda_explica_nomes(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["semrastro", "--help"])
    with pytest.raises(SystemExit):
        cli.main()
    ajuda = " ".join(capsys.readouterr().out.split())
    assert "--nomes-neutros" in ajuda
    assert "o nome do arquivo também é rastro" in ajuda
    assert "relatorio.json e resumo.json" in ajuda


# --- App web -------------------------------------------------------------------------


def _bloco_js():
    m = re.search(r"/\* início: nomes e conteúdo dos ZIPs \*/(.*?)/\* fim:", HTML, re.S)
    assert m, "marcadores do bloco de nomes sumiram da página"
    return m.group(1)


def _node(codigo):
    node = shutil.which("node")
    if not node:
        pytest.skip("node ausente")
    r = subprocess.run([node, "-e", _bloco_js() + codigo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


ITENS_JS = """
const prov={proveniencia_original:{estado:'detectado',assinante:'OpenAI',gerado_por_ia:true}};
const itens=[
  {nome:'ChatGPT Image 12 de dez.png',saida:nomeSaida(1),png:new Uint8Array([1,2]),rel:prov},
  {nome:'Gemini_Generated_Image_x.jpg',saida:nomeSaida(2),png:new Uint8Array([3]),rel:prov},
  {nome:'falhou.png',saida:nomeSaida(3),png:null,rel:{estado:'inconclusivo'}},
];
const nomes=l=>l.map(a=>a.nome);
"""


def test_nome_de_download_neutro():
    saida = _node(
        ITENS_JS
        + "console.log(JSON.stringify([nomeSaida(1),nomeSaida(42),nomeRelatorio(itens[0])]))"
    )
    assert saida == ["imagem-001.png", "imagem-042.png", "imagem-001-relatorio.json"]
    assert "-limpo" not in HTML


def test_zip_das_imagens_nao_leva_relatorio_nem_nome_original():
    imagens, relatorios = _node(
        ITENS_JS + "console.log(JSON.stringify([nomes(arquivosZip(itens,false)),"
        "nomes(arquivosZip(itens,true))]))"
    )
    assert imagens == ["imagem-001.png", "imagem-002.png"]
    assert relatorios == [
        "imagem-001-relatorio.json",
        "imagem-002-relatorio.json",
        "imagem-003-relatorio.json",
    ]
    for nome in imagens + relatorios:
        assert cli.indicio_ia(nome) is None and "/" not in nome


def test_zip_das_imagens_tem_so_os_bytes_dos_png():
    dados = _node(
        ITENS_JS + "console.log(JSON.stringify(arquivosZip(itens,false).map(a=>[...a.dados])))"
    )
    assert dados == [[1, 2], [3]]


def test_pagina_separa_relatorios_com_aviso():
    assert "$('#zip').addEventListener('click',()=>baixarZip(false));" in HTML
    assert "$('#zip-relatorios').addEventListener('click',()=>baixarZip(true));" in HTML
    assert 'id="zip-relatorios"' in HTML and "Baixar relatórios (.zip)" in HTML
    aviso = re.search(r'<p class="msg sub" id="aviso-relatorios">(.*?)</p>', HTML).group(1)
    assert "proveniência original" in aviso and "Não os compartilhe" in aviso
    # Nem o nome do ZIP anuncia a ferramenta usada.
    assert "'sem-rastro-'" not in HTML and "'relatorios/'" not in HTML


# --- Proxy reverso -------------------------------------------------------------------


def test_aviso_de_proxy_reverso_sem_token():
    avisos = " ".join(app.avisos_host("127.0.0.1", None, "meu-tunel.example, localhost"))
    assert "meu-tunel.example" in avisos and "localhost," not in avisos
    assert "SEMRASTRO_TOKEN" in avisos and "proxy reverso" in avisos
    assert app.avisos_host("127.0.0.1", "token", "meu-tunel.example") == []
    assert app.avisos_host("127.0.0.1", None, "localhost, app.localhost, 127.0.0.1, ::1") == []
    assert app.avisos_host("127.0.0.1", None, "") == []


def test_main_avisa_proxy_reverso(monkeypatch, capsys):
    import uvicorn

    class ServidorFalso:
        def __init__(self, config):
            pass

        def run(self, sockets):
            raise KeyboardInterrupt

    monkeypatch.setattr(uvicorn, "Server", ServidorFalso)
    monkeypatch.delenv("SEMRASTRO_TOKEN", raising=False)
    monkeypatch.setenv("SEMRASTRO_HOSTS", "meu-tunel.example")
    assert app.main(["--porta", "0", "--sem-navegador"]) == 0
    assert "proxy reverso" in capsys.readouterr().err
