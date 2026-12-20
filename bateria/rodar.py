"""Bateria de testes: para cada imagem, insere marca, roda combinações de etapas e mede.

Uso: python bateria/rodar.py [PASTA_DE_IMAGENS] [--gerar N]
Sem pasta, gera N imagens de IA com sd-turbo (precisa de GPU).
"""
import argparse, json, time
from pathlib import Path
from PIL import Image
from semrastro.pipeline import processar
from semrastro import detectores as D

COMBOS = [["garantido"], ["metadados"], ["metadados", "ruido_camera"], ["metadados", "regeneracao"], ["metadados", "regeneracao", "ruido_camera"]]

def gerar(n, pasta):
    import torch
    from diffusers import AutoPipelineForText2Image
    pipe = AutoPipelineForText2Image.from_pretrained("stabilityai/sd-turbo", torch_dtype=torch.float16).to("cuda")
    temas = ["retrato de uma mulher sorrindo, foto", "gato laranja num sofá", "paisagem de montanha ao pôr do sol", "rua de cidade à noite com chuva", "prato de comida, fotografia"]
    pasta.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        pipe(temas[i % len(temas)], num_inference_steps=1, guidance_scale=0.0, height=512, width=512).images[0].save(pasta / f"gerada_{i:02d}.png")

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("pasta", nargs="?", default="dados/geradas"); ap.add_argument("--gerar", type=int, default=0)
    a = ap.parse_args(); pasta = Path(a.pasta)
    if a.gerar: gerar(a.gerar, pasta)
    res = []
    for f in sorted(pasta.glob("*.png")) + sorted(pasta.glob("*.jp*g")):
        orig = D.inserir_marca_dwt(D.inserir_trustmark(Image.open(f).convert("RGB")))
        base = D.marca_dwt(orig); tm_antes = D.trustmark(orig)["trustmark"]
        for c in COMBOS:
            t = time.time(); out, rel = processar(orig, c); dt = time.time() - t
            res.append({"arquivo": f.name, "etapas": "+".join(c), "marca_antes": base["bits_ok_pct"], "marca_depois": D.marca_dwt(out)["bits_ok_pct"],
                        "metadados_depois": rel["depois"]["tem_metadados"], "trustmark_antes": tm_antes, "trustmark_depois": D.trustmark(out)["trustmark"], "arquivo_limpo": rel["arquivo_final"]["limpo"], **rel["qualidade"], "segundos": round(dt, 2)})
    Path("dados/bateria.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(f"{'etapas':38} {'marca antes':>11} {'depois':>7} {'removida':>9} {'SSIM':>6} {'PSNR':>6} {'s/img':>6} {'TrustMark':>10} {'arq.limpo':>9}")
    for c in COMBOS:
        r = [x for x in res if x["etapas"] == "+".join(c)]
        if not r: continue
        m = lambda k: sum(x[k] for x in r) / len(r)
        rem = sum(x["marca_depois"] < 85 for x in r) / len(r) * 100
        print(f"{'+'.join(c):38} {m('marca_antes'):10.1f}% {m('marca_depois'):6.1f}% {rem:8.0f}% {m('ssim'):6.3f} {m('psnr'):6.1f} {m('segundos'):6.2f} {sum(x['trustmark_antes'] for x in r):>3}->{sum(x['trustmark_depois'] for x in r):<3}/{len(r):<2} {sum(x['arquivo_limpo'] for x in r):>5}/{len(r)}")

if __name__ == "__main__":
    main()
