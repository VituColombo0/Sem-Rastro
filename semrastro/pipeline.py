"""Roda uma sequência de plugins e gera o relatório de cada arquivo."""
from PIL import Image
from .plugins import carregar_todos
from . import detectores

PADRAO = ["metadados", "ruido_camera"]

def processar(img: Image.Image, etapas=None, params=None):
    reg = carregar_todos(); params = params or {}
    rel = {"antes": detectores.metadados(img), "etapas": []}
    atual = img
    etapas = [e for e in (etapas or PADRAO) if e != "metadados"] + ["metadados"]  # limpeza sempre por último
    for nome in etapas:
        r = reg[nome](**params.get(nome, {})).aplicar(atual)
        rel["etapas"].append({"plugin": nome, "versao": reg[nome].versao, **r.relatorio})
        atual = r.imagem
    rel["depois"] = detectores.metadados(atual)
    rel["qualidade"] = detectores.qualidade(img, atual)
    return atual, rel
