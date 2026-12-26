"""O app web em GET / é autocontido e traz os elementos principais."""

import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from semrastro.api import app
from semrastro.pagina import HTML
from semrastro.pipeline import COMPLETO


@pytest.fixture(scope="module")
def pagina():
    r = TestClient(app).get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    return r.text


def test_pagina_inicial(pagina):
    assert "Sem-Rastro" in pagina and "limpar" in pagina
    assert pagina == HTML


def test_entrada_varios_arquivos_e_arrastar(pagina):
    assert re.search(r'<input type="file" id="arquivos"[^>]*multiple', pagina)
    assert '<label class="soltar" id="zona" for="arquivos">' in pagina
    for evento in ("'drop'", "'dragover'", "'paste'"):
        assert evento in pagina


def test_modos_completo_e_rapido(pagina):
    assert "Completo (recomendado): metadados + C2PA + marcas d’água" in pagina
    assert "Rápido: só metadados e C2PA" in pagina
    assert f"completo:'{','.join(COMPLETO)}'" in pagina
    assert "rapido:'metadados'" in pagina


def test_resultado_por_arquivo(pagina):
    for trecho in (
        "Baixar todas (.zip)",
        "Baixar PNG",
        "Baixar relatório",
        "Relatório completo (JSON)",
        "'imagem-'+String(n).padStart(3,'0')+'.png'",
        "class:'comparador'",
        "type:'range'",
        "proveniencia_original",
        "manifesto remoto (não buscado)",
        "Assinado por ",
        "SSIM",
        "LPIPS",
        "Marcas d’água na saída",
        "<progress",
    ):
        assert trecho in pagina, trecho


def test_zip_proprio_e_token(pagina):
    assert "0x04034b50" in pagina and "0x02014b50" in pagina and "0x06054b50" in pagina
    assert "0xEDB88320" in pagina
    assert "sessionStorage" in pagina and "'Bearer '" in pagina
    assert "fetch('saude'" in pagina and "sem GPU: modo completo fica lento" in pagina


def test_acessivel_e_sem_recurso_externo(pagina):
    assert 'lang="pt-BR"' in pagina
    assert 'aria-live="polite"' in pagina
    assert '<label for="token">' in pagina and "<legend>Modo</legend>" in pagina
    assert ":focus-visible" in pagina and "prefers-color-scheme: light" in pagina
    assert "Uso responsável" in pagina
    assert "https://" not in pagina
    assert "http://" not in pagina.replace("xmlns=%27http://www.w3.org/2000/svg%27", "")
    assert not re.search(r'<(script|link|img|iframe)[^>]+(src|href)="(?!data:)', pagina)
    assert "innerHTML" not in pagina


def test_favicon_sem_404():
    assert TestClient(app).get("/favicon.ico").status_code == 204


def _funcoes_js(*nomes):
    """Recorta da página as funções/constantes pedidas (para rodar no Node)."""
    trechos = []
    for nome in nomes:
        m = re.search(rf"^(const {nome}=.*?;|function {nome}\(.*?\n\}})$", HTML, re.M | re.S)
        assert m, nome
        trechos.append(m.group(1))
    return "\n".join(trechos)


def _node(codigo):
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js ausente")
    saida = subprocess.run([node, "-e", codigo], capture_output=True, text=True, timeout=30)
    assert saida.returncode == 0, saida.stderr
    return json.loads(saida.stdout)


def test_tipo_fonte_traduz_termos_iptc():
    # Imagens do Google chegam com "algorithmicallyEnhanced"; antes o cartão mostrava o termo cru.
    js = _funcoes_js("texto", "FONTES", "tipoFonte")
    casos = [
        "http://cv.iptc.org/newscodes/digitalsourcetype/algorithmicallyEnhanced",
        "trainedAlgorithmicMedia",
        "compositeWithTrainedAlgorithmicMedia",
        "algorithmicMedia",
        "digitalCapture",
        "minorHumanEdits",
        "desconhecido/outraCoisa",
    ]
    r = _node(js + f"\nconsole.log(JSON.stringify({casos!r}.map(tipoFonte)))")
    assert r == [
        "aprimorado por algoritmo",
        "gerado por IA",
        "editado com IA",
        "gerado por algoritmo",
        "foto de câmera",
        "pequenas edições humanas",
        "outraCoisa",
    ]


def test_metadados_entrada_inclui_c2pa_da_proveniencia():
    # PNG da OpenAI: antes.chaves vem vazio, mas o arquivo tinha manifesto C2PA.
    js = _funcoes_js("metadadosEntrada")
    r = _node(
        js
        + """
const casos=[
 {antes:{chaves:[]},proveniencia_original:{metadados:['c2pa']}},
 {antes:{chaves:['exif','dpi']},proveniencia_original:{metadados:['c2pa','exif','xmp']}},
 {antes:{chaves:['exif']}},
 {antes:{chaves:['icc_profile','jfif']},proveniencia_original:{metadados:['icc']}},
 {},
];
console.log(JSON.stringify(casos.map(metadadosEntrada)));"""
    )
    assert r == [["c2pa"], ["exif", "dpi", "c2pa", "xmp"], ["exif"], ["icc_profile", "jfif"], []]


def test_token_em_form_que_nao_envia(pagina):
    # Senha fora de <form> gera aviso no console; o form nunca recarrega a página.
    assert '<form class="linha" id="form-token"' in pagina
    assert "$('#form-token').addEventListener('submit',e=>e.preventDefault())" in pagina
