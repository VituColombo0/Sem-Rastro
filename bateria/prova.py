"""Prova independente e pareada. Execute com python -m bateria.prova."""

import argparse
import io
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from statistics import mean

import numpy as np
from PIL import Image, ImageOps

from semrastro import detectores
from semrastro.arquivos import publicar, publicar_json
from semrastro.experimentos import amostras, medir, nova_execucao, referencia
from semrastro.imagens import validar
from semrastro.percepcao import META_LPIPS, META_SSIM, atende_metas, lpips
from semrastro.pipeline import COMPLETO

from . import espectro
from .assinatura import ARQUIVOS, CHAVE, Assinatura

# As duas últimas nunca entraram na calibração do modo cego: medem marcas desconhecidas.
FAMILIAS = ("dwt_novo", "rivagan", "stable_signature", "trustmark", "dwt_dct", "espectro")
DESCONHECIDAS = ("dwt_dct", "espectro")
LIMIAR = 0.85


def carga(semente, familia, identificador):
    """Varia as mensagens de DWT, RivaGAN e TrustMark por arquivo. A assinatura SD2 tem chave pública fixa."""
    digest = sha256(f"{semente}/{familia}/{identificador}".encode()).digest()
    if familia == "stable_signature":
        return np.array([int(i) for i in CHAVE], dtype=np.uint8)
    if familia == "trustmark":
        return digest.hex()[:8]
    if familia == "rivagan":
        return np.unpackbits(np.frombuffer(digest[:4], np.uint8))
    if familia == "espectro":
        return np.unpackbits(np.frombuffer(digest[:4], np.uint8))
    if familia in ("dwt_novo", "dwt_dct"):
        return np.unpackbits(np.frombuffer(digest.hex()[:12].encode("ascii"), np.uint8))
    raise ValueError(familia)


def correspondencia(esperado, lido):
    esperado = np.asarray(esperado)
    bits = np.asarray(lido).flatten()
    if (
        not bits.size
        or esperado.shape != bits.shape
        or not np.isin(esperado, [0, 1]).all()
        or not np.isin(bits, [0, 1]).all()
    ):
        raise ValueError("Bits ausentes ou inválidos")
    acertos = int(np.count_nonzero(esperado == bits))
    return {
        "bits": len(bits),
        "acertos": acertos,
        "fracao": acertos / len(bits),
        "positivo": acertos / len(bits) >= LIMIAR,
        "invertida": (len(bits) - acertos) / len(bits) >= LIMIAR,
    }


class Ensaio:
    def __init__(self, familia, modelos):
        if familia not in FAMILIAS:
            raise ValueError(familia)
        self.familia = familia
        self.assinatura = Assinatura(modelos) if familia == "stable_signature" else None
        self.metodo = {"rivagan": "rivaGan", "dwt_dct": "dwtDct"}.get(familia, "dwtDctSvd")
        if familia == "rivagan":
            from imwatermark import WatermarkEncoder

            WatermarkEncoder.loadModel()

    def aplicar(self, img, bits):
        if self.familia == "trustmark":
            return detectores.inserir_trustmark(img, bits)
        if self.assinatura:
            return self.assinatura.marcar(img)
        if self.familia == "espectro":
            return espectro.marcar(img, bits)
        import cv2
        from imwatermark import WatermarkEncoder

        enc = WatermarkEncoder()
        enc.set_watermark("bits", bits.tolist())
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        resultado = enc.encode(bgr, self.metodo)
        return Image.fromarray(cv2.cvtColor(resultado, cv2.COLOR_BGR2RGB))

    def conferir(self, img, bits):
        if self.familia == "trustmark":
            texto, presente, _ = detectores.modelo_trustmark().decode(img.convert("RGB"))
            if not isinstance(presente, (bool, np.bool_)):
                raise ValueError("Leitura TrustMark inconclusiva")
            return {
                "positivo": bool(presente),
                "mensagem_confere": bool(presente and texto == bits),
            }
        if self.assinatura:
            return correspondencia(bits, self.assinatura.ler(img))
        if self.familia == "espectro":
            return correspondencia(bits, espectro.ler(img, len(bits)))
        import cv2
        from imwatermark import WatermarkDecoder

        dec = WatermarkDecoder("bits", len(bits))
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        return correspondencia(bits, dec.decode(bgr, self.metodo))


def fonte_rgb(arquivo):
    with Image.open(arquivo) as original:
        validar(original)
        return ImageOps.fit(
            ImageOps.exif_transpose(original).convert("RGB"),
            (512, 512),
            method=Image.Resampling.LANCZOS,
        )


def preparar(pasta, desenvolvimento):
    extensoes = {".png", ".jpg", ".jpeg"}
    usados = {
        sha256(fonte_rgb(f).tobytes()).hexdigest() for f in amostras(desenvolvimento, extensoes)
    }
    fontes = []
    for f in amostras(pasta, extensoes):
        info = referencia(f)
        pixels = sha256(fonte_rgb(f).tobytes()).hexdigest()
        if pixels in usados:
            raise ValueError(f"Fonte duplicada ou já usada no desenvolvimento: {f.name}")
        usados.add(pixels)
        info["sha256_rgb512"] = pixels
        fontes.append((f, info))
    return fontes


def rastrear_sinais(relatorio, controle, entrada):
    """Confere sinais da saída nas duas referências, sem mudar o veredito."""
    rastreio = {}
    for nome, medir_sinal in (
        ("trustmark", detectores.medir_trustmark),
        ("dwt", detectores.medir_dwt),
    ):
        if relatorio[f"{nome}_final"]["estado"] != "detectado":
            continue
        fonte = medir_sinal(controle)["estado"]
        antes = medir_sinal(entrada)["estado"]
        rastreio[nome] = {
            "controle": fonte,
            "entrada": antes,
            "saida": "detectado",
            "apenas_na_saida": fonte == antes == "nao_detectado",
        }
    return rastreio


def sinal(leitura):
    return leitura["positivo"] or leitura.get("invertida", False)


def entrada_valida(antes, controle):
    return antes["positivo"] and antes.get("mensagem_confere", True) and not sinal(controle)


def avaliar(prova, img, bits, destino):
    # O arquivo não marcado existe apenas como controle. A única entrada do
    # processador é a imagem marcada. Não há segunda tentativa após o veredito.
    marcada = prova.aplicar(img, bits)
    buffer = io.BytesIO()
    marcada.save(buffer, "PNG")
    entrada = buffer.getvalue()
    publicar(destino / "entrada.png", entrada)
    with Image.open(io.BytesIO(entrada)) as pixels:
        saida, medicao = medir(pixels, COMPLETO)
    publicar(destino / "saida.png", saida.png)
    with Image.open(destino / "saida.png") as final:
        antes = prova.conferir(marcada, bits)
        depois = prova.conferir(final, bits)
        controle = prova.conferir(img, bits)
        distancia_fonte = lpips(img, final)
    q = saida.relatorio["qualidade"]
    valida = entrada_valida(antes, controle)
    conjunta = (
        valida
        and not sinal(depois)
        and q["atingiu_meta"]
        and atende_metas(q["ssim"], q["lpips"])
        and not q["pixels_identicos"]
        and saida.relatorio["arquivo_final"]["limpo"]
        and saida.relatorio["estado"] == "processado_sem_confirmacao"
    )
    rastreio = rastrear_sinais(saida.relatorio, img, marcada)
    # Marca inserida sumiu e a qualidade passou, mas o leitor do próprio pipeline
    # acusou um sinal que não existia nem na fonte nem na entrada: alarme falso.
    alarme_falso = (
        valida
        and not conjunta
        and not sinal(depois)
        and q["atingiu_meta"]
        and saida.relatorio["arquivo_final"]["limpo"]
        and saida.relatorio["estado"] == "sinal_detectado"
        and bool(rastreio)
        and all(r["apenas_na_saida"] for r in rastreio.values())
    )
    return {
        **medicao,
        "alarme_falso_leitor": alarme_falso,
        "entrada_sha256": sha256(entrada).hexdigest(),
        "controle": controle,
        "antes": antes,
        "depois": depois,
        "valida": valida,
        "atingiu_criterio": conjunta,
        "rastreio_sinais": rastreio,
        "lpips_fonte": distancia_fonte,
    }


def consolidar(linhas):
    validas = [item for item in linhas if item["valida"]]
    qs = [item["relatorio"]["qualidade"] for item in linhas]
    return {
        "processadas": len(linhas),
        "positivas_antes": sum(item["antes"]["positivo"] for item in linhas),
        "falsos_positivos_controle": sum(sinal(item["controle"]) for item in linhas),
        "validas": len(validas),
        "negativas_depois_entre_validas": sum(not sinal(item["depois"]) for item in validas),
        "inversoes_entre_validas": sum(item["depois"].get("invertida", False) for item in validas),
        "casos_com_sinal_apenas_na_saida": sum(
            any(s["apenas_na_saida"] for s in item.get("rastreio_sinais", {}).values())
            for item in validas
        ),
        "atingiram_criterio": sum(item["atingiu_criterio"] for item in validas),
        "marca_inserida_removida": sum(not sinal(item["depois"]) for item in validas),
        "falhas_so_por_alarme_falso": sum(
            item.get("alarme_falso_leitor", False) for item in validas
        ),
        "qualidade_aprovada": sum(atende_metas(q["ssim"], q["lpips"]) for q in qs),
        "ssim_medio": mean(q["ssim"] for q in qs) if qs else None,
        "ssim_minimo": min((q["ssim"] for q in qs), default=None),
        "lpips_medio": mean(q["lpips"] for q in qs) if qs else None,
        "lpips_maximo": max((q["lpips"] for q in qs), default=None),
        "lpips_fonte_medio": mean(item["lpips_fonte"] for item in linhas) if linhas else None,
    }


def codigo_saida(grupos, erros):
    if erros or not grupos or any(not g["validas"] for g in grupos.values()):
        return 1
    return 3 if any(g["atingiram_criterio"] != g["validas"] for g in grupos.values()) else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pasta", type=Path)
    ap.add_argument("--desenvolvimento", type=Path, default=Path("dados/mix"))
    ap.add_argument("--modelos", type=Path, default=Path("dados/modelos/stable-signature"))
    ap.add_argument("--saida", default="dados/execucoes")
    ap.add_argument("--semente", default=None)
    ap.add_argument("--familias", nargs="+", choices=FAMILIAS, default=FAMILIAS)
    args = ap.parse_args()
    if len(set(args.familias)) != len(args.familias):
        ap.error("Família repetida")
    fontes = preparar(args.pasta, args.desenvolvimento)
    pasta = nova_execucao(args.saida, "prova")
    semente = args.semente or token_hex(16)
    protocolo = {
        "semente": semente,
        "familias": args.familias,
        "fontes": [info for _, info in fontes],
        "ssim_exclusivo": META_SSIM,
        "lpips_exclusivo": META_LPIPS,
        "trustmark": "Q, texto exato na entrada e presença de qualquer mensagem na saída",
        "limiar_bits_inclusivo": LIMIAR,
        "rejeitar_mensagem_invertida": True,
        "lado": 512,
        "pesos_stable_signature": ARQUIVOS,
    }
    publicar_json(pasta / "protocolo.json", protocolo)
    print(pasta, flush=True)
    grupos = {}
    erros = []
    for familia in args.familias:
        prova = Ensaio(familia, args.modelos)
        linhas = []
        for arquivo, info in fontes:
            try:
                img = fonte_rgb(arquivo)
                if (
                    referencia(arquivo)["sha256"] != info["sha256"]
                    or sha256(img.tobytes()).hexdigest() != info["sha256_rgb512"]
                ):
                    raise ValueError("A fonte mudou após a preparação da prova")
                bits = carga(semente, familia, info["sha256"])
                destino = pasta / familia / info["sha256"]
                dados = avaliar(prova, img, bits, destino)
                linha = {**info, **dados}
                publicar_json(destino / "resultado.json", linha)
                linhas.append(linha)
            except Exception as exc:
                erros.append(
                    {
                        "familia": familia,
                        **info,
                        "erro": type(exc).__name__,
                        "detalhe": str(exc)[:300],
                    }
                )
                print(erros[-1], flush=True)
                if len(linhas) == 0 and len(erros) >= 2:
                    publicar_json(pasta / "falhas.json", erros)
                    raise
            print(familia, len(linhas), "/", len(fontes), flush=True)
        publicar_json(pasta / (familia + ".json"), linhas)
        grupos[familia] = consolidar(linhas)
        print(grupos[familia], flush=True)
        del prova
    codigo = codigo_saida(grupos, erros)
    publicar_json(pasta / "resumo.json", {"grupos": grupos, "erros": erros, "codigo_saida": codigo})
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
