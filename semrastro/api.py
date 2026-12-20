"""API web: POST /limpar (arquivo) e GET /plugins."""
import base64, io
from fastapi import FastAPI, UploadFile, Form
from PIL import Image
from .pipeline import processar, PADRAO
from .plugins import carregar_todos

app = FastAPI(title="Sem-Rastro")

@app.get("/plugins")
def plugins():
    return {n: {"versao": c.versao, "parametros": c.parametros} for n, c in carregar_todos().items()}

@app.post("/limpar")
async def limpar(arquivo: UploadFile, etapas: str = Form(",".join(PADRAO))):
    img, rel = processar(Image.open(io.BytesIO(await arquivo.read())), etapas.split(","))
    buf = io.BytesIO(); img.save(buf, "PNG")
    return {"relatorio": rel, "imagem_png_base64": base64.b64encode(buf.getvalue()).decode()}
