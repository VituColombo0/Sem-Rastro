"""Desenvolvimento com marcas conhecidas. Estes itens não entram na prova."""

import argparse
from io import BytesIO
from statistics import mean

from PIL import Image

from semrastro import detectores as D
from semrastro.arquivos import publicar_json
from semrastro.experimentos import amostras, medir, nova_execucao, referencia, resumo_tempo
from semrastro.percepcao import META_SSIM, atende_metas
from semrastro.pipeline import COMPLETO
from semrastro.plugins.regeneracao import Regeneracao

COMBOS = {
    "completo": COMPLETO,
    "metadados": ("metadados",),
    "ruido": ("ruido_camera",),
    "regeneracao": ("regeneracao",),
    "regeneracao_ruido": ("regeneracao", "ruido_camera"),
}


def gerar(n, pasta, semente):
    import torch
    from diffusers import AutoPipelineForText2Image

    pipe = AutoPipelineForText2Image.from_pretrained(
        "stabilityai/sd-turbo", revision=Regeneracao.revisao, dtype=torch.float16
    ).to("cuda")
    temas = [
        "retrato de uma mulher sorrindo, foto",
        "gato laranja num sofá",
        "paisagem de montanha ao pôr do sol",
        "rua de cidade à noite com chuva",
        "prato de comida, fotografia",
    ]
    pasta.mkdir()
    for i in range(n):
        rng = torch.Generator("cuda").manual_seed(semente + i)
        pipe(
            temas[i % len(temas)],
            generator=rng,
            num_inference_steps=1,
            guidance_scale=0.0,
            height=512,
            width=512,
        ).images[0].save(pasta / f"gerada_{i:03d}.png")


def sinais(img):
    return {**D.marca_dwt(img), **D.trustmark(img)}


def taxas(linhas, chave):
    positivos = [r for r in linhas if r["antes"][chave]]

    def detectada(r):
        depois = r["depois"]
        return depois[chave] or (chave == "marca_presente" and depois.get("invertida", False))

    ausentes = sum(not detectada(r) for r in positivos)
    return {
        "positivos_iniciais": len(positivos),
        "positivos_finais": sum(detectada(r) for r in linhas),
        "sem_sinal_entre_positivos": ausentes,
        "fracao_condicional": ausentes / len(positivos) if positivos else None,
    }


def consolidar(linhas):
    ssims = [
        r["relatorio"]["qualidade"]["ssim"]
        for r in linhas
        if r["relatorio"]["qualidade"]["ssim"] is not None
    ]
    lpips = [
        r["relatorio"]["qualidade"]["lpips"]
        for r in linhas
        if r["relatorio"]["qualidade"].get("lpips") is not None
    ]
    sem_sinais = [
        r["relatorio"]["qualidade"]
        for r in linhas
        if r["antes"]["marca_presente"]
        and r["antes"]["trustmark"]
        and not r["depois"]["marca_presente"]
        and not r["depois"].get("invertida", False)
        and not r["depois"]["trustmark"]
        and r["relatorio"]["estado"] in {"processado_sem_confirmacao", "ok"}
        and r["relatorio"]["arquivo_final"]["limpo"]
        and not r["relatorio"]["qualidade"].get("pixels_identicos", False)
    ]
    return {
        "lpips_medio": mean(lpips) if lpips else None,
        "n": len(linhas),
        "tempo": resumo_tempo(linhas),
        "ssim": mean(ssims) if ssims else None,
        "ssim_085": sum(x > META_SSIM for x in ssims),
        "ssim_minimo": min(ssims) if ssims else None,
        "ambas_antes": sum(
            r["antes"]["marca_presente"] and r["antes"]["trustmark"] for r in linhas
        ),
        "ambas_removidas_ssim_acima_085": sum((q["ssim"] or 0) > META_SSIM for q in sem_sinais),
        "ambas_removidas_ssim_e_lpips": sum(
            atende_metas(q["ssim"], q.get("lpips")) for q in sem_sinais
        ),
        "dwt": taxas(linhas, "marca_presente"),
        "trustmark": taxas(linhas, "trustmark"),
        "png_valido": sum(r["relatorio"]["arquivo_final"]["limpo"] for r in linhas),
        "sinal_detectado": sum(r["relatorio"]["estado"] == "sinal_detectado" for r in linhas),
        "inconclusivos": sum(r["relatorio"]["estado"] == "inconclusivo" for r in linhas),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta", nargs="?", default="dados/geradas")
    ap.add_argument("--gerar", type=int, default=0)
    ap.add_argument("--semente", type=int, default=0)
    ap.add_argument("--saida", default="dados/execucoes")
    a = ap.parse_args()
    destino = nova_execucao(a.saida, "desenvolvimento")
    pasta = a.pasta
    if a.gerar:
        pasta = destino / "geradas"
        gerar(a.gerar, pasta, a.semente)
    falhas = []
    resultados = {k: [] for k in COMBOS}
    controles = []
    for f in amostras(pasta, {".png", ".jpg", ".jpeg"}):
        try:
            with Image.open(f) as entrada:
                img = entrada.convert("RGB")
            fonte = referencia(f)
            tm = D.inserir_trustmark(img)
            orig = D.inserir_marca_dwt(tm)
            controles.append(
                {
                    **fonte,
                    "sem_insercao": sinais(img),
                    "so_dwt": sinais(D.inserir_marca_dwt(img)),
                    "so_trustmark": sinais(tm),
                    "ambas": sinais(orig),
                }
            )
        except Exception as exc:
            falhas.append({"arquivo": f.name, "fase": "controle", "erro": type(exc).__name__})
            continue
        for grupo, etapas in COMBOS.items():
            try:
                saida, medicao = medir(orig, etapas)
                with Image.open(BytesIO(saida.png)) as gravada:
                    depois = sinais(gravada)
                resultados[grupo].append(
                    {
                        **fonte,
                        **medicao,
                        "antes": controles[-1]["ambas"],
                        "depois": depois,
                    }
                )
            except Exception as exc:
                falhas.append({"arquivo": f.name, "fase": grupo, "erro": type(exc).__name__})
        print(f.name, flush=True)
    publicar_json(destino / "controles.json", controles)
    resumo = {}
    for grupo, linhas in resultados.items():
        publicar_json(destino / (grupo + ".json"), linhas)
        resumo[grupo] = consolidar(linhas)
        print(grupo, resumo[grupo])
    publicar_json(
        destino / "resumo.json",
        {
            "grupos": resumo,
            "erros": falhas,
            "semente_geracao": a.semente if a.gerar else None,
            "limiar_dwt_pct": 85,
        },
    )
    print(destino)
    return int(bool(falhas) or any(g["inconclusivos"] for g in resumo.values()))


if __name__ == "__main__":
    raise SystemExit(main())
