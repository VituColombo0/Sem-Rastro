"""Uso: semrastro ENTRADA SAIDA [--etapas metadados,ruido_camera,regeneracao]"""
import argparse, json
from pathlib import Path
from PIL import Image
from .pipeline import processar, PADRAO

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("entrada"); ap.add_argument("saida")
    ap.add_argument("--etapas", default=",".join(PADRAO))
    a = ap.parse_args()
    ent, sai = Path(a.entrada), Path(a.saida)
    arquivos = [p for p in ent.rglob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}] if ent.is_dir() else [ent]
    sai.mkdir(parents=True, exist_ok=True)
    relatorios = {}
    for f in arquivos:
        img, rel = processar(Image.open(f), a.etapas.split(","))
        img.save(sai / (f.stem + ".png")); relatorios[f.name] = rel
        print(f"{f.name}: SSIM {rel['qualidade']['ssim']}  metadados {rel['antes']['tem_metadados']} -> {rel['depois']['tem_metadados']}")
    (sai / "relatorio.json").write_text(json.dumps(relatorios, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
