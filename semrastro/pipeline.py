"""Roda uma sequência de plugins e gera o relatório de cada arquivo."""
from PIL import Image
try:
    import pillow_heif; pillow_heif.register_heif_opener()  # abre HEIC/HEIF (iPhone)
except ImportError:
    pass
from .plugins import carregar_todos
from . import detectores

PADRAO = ["metadados", "ruido_camera"]
COMPLETO = ["garantido", "ruido_camera", "metadados"]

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
    import io
    buf = io.BytesIO(); atual.save(buf, "PNG")
    rel["arquivo_final"] = detectores.verificar_arquivo(buf.getvalue())
    return atual, rel
