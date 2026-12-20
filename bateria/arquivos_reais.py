"""Bateria com arquivos reais: C2PA (Content Credentials) e classificador de imagem de IA.

Uso: python bateria/arquivos_reais.py --c2pa dados/web/c2pa --ia dados/web/hf/0 --reais dados/web/hf/1
"""
import argparse, io, json
from pathlib import Path
from PIL import Image
from semrastro.pipeline import processar
from semrastro import detectores as D

def png_bytes(img):
    b = io.BytesIO(); img.save(b, "PNG"); return b.getvalue()

def media(xs): xs = [x for x in xs if x is not None]; return sum(xs) / len(xs) if xs else float("nan")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--c2pa"); ap.add_argument("--ia"); ap.add_argument("--reais")
    ap.add_argument("--etapas", default="regeneracao,ruido_camera")
    a = ap.parse_args(); etapas = a.etapas.split(","); res = {}
    if a.c2pa:
        linhas = []
        for f in sorted(Path(a.c2pa).glob("*.jp*g")):
            antes = D.c2pa_bytes(f.read_bytes())["c2pa"]
            out, rel = processar(Image.open(f), ["metadados"])
            linhas.append({"arquivo": f.name, "c2pa_antes": antes, "c2pa_depois": D.c2pa_bytes(png_bytes(out), "image/png")["c2pa"], "ssim": rel["qualidade"]["ssim"]})
        res["c2pa"] = linhas
        print(f"C2PA: {sum(l['c2pa_antes'] for l in linhas)}/{len(linhas)} com manifesto antes, {sum(l['c2pa_depois'] for l in linhas)} depois (SSIM médio {media([l['ssim'] for l in linhas]):.3f})")
    for nome, pasta in (("ia", a.ia), ("reais", a.reais)):
        if not pasta: continue
        linhas = []
        for f in sorted(Path(pasta).glob("*.png")):
            img = Image.open(f); out, rel = processar(img, etapas)
            linhas.append({"arquivo": f.name, "prob_ia_antes": D.parece_ia(img)["prob_ia"], "prob_ia_depois": D.parece_ia(out)["prob_ia"], **rel["qualidade"]})
        res[nome] = linhas
        print(f"{nome:6}: prob. de IA {media([l['prob_ia_antes'] for l in linhas]):.2f} -> {media([l['prob_ia_depois'] for l in linhas]):.2f}  "
              f"| classificadas IA (>0,5) {sum((l['prob_ia_antes'] or 0)>0.5 for l in linhas)} -> {sum((l['prob_ia_depois'] or 0)>0.5 for l in linhas)} de {len(linhas)}  | SSIM {media([l['ssim'] for l in linhas]):.3f}")
    Path("dados/bateria_reais.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
