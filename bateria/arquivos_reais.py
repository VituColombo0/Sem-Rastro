"""Reprodução com amostras C2PA e grupos rotulados de imagens."""

import argparse
from statistics import mean

from PIL import Image

from semrastro import detectores as D
from semrastro.arquivos import publicar_json
from semrastro.experimentos import amostras, medir, nova_execucao, referencia, resumo_tempo
from semrastro.pipeline import planejar


def contagem(linhas, chave):
    validos = [r[chave] for r in linhas if r[chave] is not None]
    return {
        "validos": len(validos),
        "positivos": sum(x > 0.5 for x in validos),
        "ausentes": len(linhas) - len(validos),
    }


def main():
    ap = argparse.ArgumentParser()
    for nome in ("c2pa", "ia", "reais"):
        ap.add_argument("--" + nome)
    ap.add_argument("--etapas", default="regeneracao,ruido_camera")
    ap.add_argument("--saida", default="dados/execucoes")
    a = ap.parse_args()
    if not any((a.c2pa, a.ia, a.reais)):
        ap.error("Informe --c2pa, --ia ou --reais")
    planejar(a.etapas)
    destino = nova_execucao(a.saida, "reais")
    resumo = {}
    falhas = []
    for grupo, pasta in (("c2pa", a.c2pa), ("ia", a.ia), ("reais", a.reais)):
        if not pasta:
            continue
        eh_c2pa = grupo == "c2pa"
        linhas = []
        for f in amostras(pasta, {".jpg", ".jpeg"} if eh_c2pa else {".png"}):
            try:
                with Image.open(f) as img:
                    saida, medicao = medir(img, ["metadados"] if eh_c2pa else a.etapas)
                    if eh_c2pa:
                        entrada = D.c2pa_bytes(f.read_bytes())
                        final = saida.relatorio["arquivo_final"]["c2pa"]
                        antes, depois = entrada["c2pa"], final["c2pa"]
                        medicao["manifesto_entrada"] = entrada
                    else:
                        antes = D.parece_ia(img)["prob_ia"]
                        depois = D.parece_ia(saida.imagem)["prob_ia"]
                    linhas.append({**referencia(f), **medicao, "antes": antes, "depois": depois})
            except Exception as exc:
                falhas.append({"grupo": grupo, "arquivo": f.name, "erro": type(exc).__name__})
        publicar_json(destino / (grupo + ".json"), linhas)
        pares = [(r["antes"], r["depois"]) for r in linhas if None not in (r["antes"], r["depois"])]
        ssims = [
            r["relatorio"]["qualidade"]["ssim"]
            for r in linhas
            if r["relatorio"]["qualidade"]["ssim"] is not None
        ]
        resumo[grupo] = {
            "antes": contagem(linhas, "antes"),
            "depois": contagem(linhas, "depois"),
            "positivo_para_negativo": sum(x > 0.5 >= y for x, y in pares),
            "negativo_para_positivo": sum(y > 0.5 >= x for x, y in pares),
            "ssim": mean(ssims) if ssims else None,
            "tempo": resumo_tempo(linhas),
        }
        print(grupo, resumo[grupo], flush=True)
    publicar_json(destino / "resumo.json", {"grupos": resumo, "erros": falhas, "limiar_ia": 0.5})
    print(destino)
    return int(
        bool(falhas) or any(g[k]["ausentes"] for g in resumo.values() for k in ("antes", "depois"))
    )


if __name__ == "__main__":
    raise SystemExit(main())
