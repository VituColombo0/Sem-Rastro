"""Ensaio de foto editada por IA: monta o arquivo, limpa com o Sem-Rastro e confere de fora.

Simula o que editores com IA (preenchimento generativo, "borracha mágica") deixam numa foto de
câmera: EXIF com câmera, GPS e miniatura da foto ORIGINAL, XMP com DigitalSourceType
compositeWithTrainedAlgorithmicMedia, histórico de edição e miniatura embutida, bloco Photoshop
(APP13), comentário JPEG, perfil ICC, manifesto C2PA assinado com a ação c2pa.edited e a foto
original como ingrediente, e três marcas d'água invisíveis (TrustMark, DWT-DCT-SVD e espalhamento
espectral). A região editada é redesenhada pelo SD-Turbo.

A conferência da saída é independente do verificador do próprio pipeline: leitor oficial do C2PA
sem rede, busca de assinaturas byte a byte, lista de blocos do contêiner, EXIF/XMP/ICC pelo Pillow
e os três leitores de marca.

Uso (precisa de GPU para a edição e para o modo completo, e do pacote piexif):
    python bateria/foto_editada.py dados/web/hf/1 dados/execucoes/foto_editada --limite 6
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageFilter

from bateria import espectro
from semrastro import detectores as D

IPTC = "http://cv.iptc.org/newscodes/digitalsourcetype/"
FIXTURES = "https://raw.githubusercontent.com/contentauth/c2pa-python/main/tests/fixtures/"
BITS_ESPECTRO = [1, 0, 1, 1, 0, 0, 1, 0] * 4

# Assinaturas que não podem aparecer em nenhum byte do arquivo limpo.
ASSINATURAS = [
    b"c2pa",
    b"jumb",
    b"jumd",
    b"caBX",
    b"cbor",
    b"Exif",
    b"eXIf",
    b"http://ns.adobe.com",
    b"x:xmpmeta",
    b"xmpGImg",
    b"8BIM",
    b"Photoshop",
    b"Canon",
    b"EOS R6",
    b"Fulano",
    b"trainedAlgorithmic",
    b"compositeWith",
    b"Generative",
    b"Firefly",
    b"ICC_PROFILE",
    b"iCCP",
    b"tEXt",
    b"iTXt",
    b"zTXt",
    b"GPS",
]


def _baixar_certificados(pasta: Path) -> tuple[bytes, bytes]:
    """Certificado e chave de TESTE públicos do c2pa-python (não confiáveis por nenhum verificador)."""
    import urllib.request

    saida = []
    for nome in ("es256_certs.pem", "es256_private.key"):
        alvo = pasta / nome
        if not alvo.exists():
            with urllib.request.urlopen(FIXTURES + nome, timeout=30) as r:  # noqa: S310 (URL fixa)
                alvo.write_bytes(r.read())
        saida.append(alvo.read_bytes())
    return saida[0], saida[1]


def _editar_regiao(img: Image.Image, pipe, semente: int) -> Image.Image:
    """Redesenha um retângulo central com o SD-Turbo e cola de volta com borda suave."""
    import torch

    w, h = img.size
    caixa = (int(w * 0.3), int(h * 0.3), int(w * 0.7), int(h * 0.7))
    recorte = img.crop(caixa).resize((512, 512), Image.LANCZOS)
    g = torch.Generator("cuda").manual_seed(semente)
    novo = (
        pipe(
            "a bright red umbrella, photo",
            image=recorte,
            strength=0.75,
            num_inference_steps=4,
            guidance_scale=0.0,
            generator=g,
        )
        .images[0]
        .resize((caixa[2] - caixa[0], caixa[3] - caixa[1]), Image.LANCZOS)
    )
    mascara = Image.new("L", novo.size, 0)
    margem = max(4, min(novo.size) // 10)
    mascara.paste(255, (margem, margem, novo.width - margem, novo.height - margem))
    saida = img.copy()
    saida.paste(novo, caixa[:2], mascara.filter(ImageFilter.GaussianBlur(margem / 2)))
    return saida


def _miniatura_jpeg(img: Image.Image, lado: int = 160) -> bytes:
    mini = img.copy()
    mini.thumbnail((lado, lado))
    buf = io.BytesIO()
    mini.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def _xmp(miniatura_original: bytes) -> bytes:
    b64 = base64.b64encode(miniatura_original).decode()
    return f"""<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"
 xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#"
 xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:xmpGImg="http://ns.adobe.com/xap/1.0/g/img/">
<Iptc4xmpExt:DigitalSourceType>{IPTC}compositeWithTrainedAlgorithmicMedia</Iptc4xmpExt:DigitalSourceType>
<xmp:CreatorTool>Adobe Photoshop 27.0 (Generative Fill, Firefly)</xmp:CreatorTool>
<dc:creator><rdf:Seq><rdf:li>Fulano de Tal</rdf:li></rdf:Seq></dc:creator>
<photoshop:DocumentAncestors><rdf:Bag><rdf:li>xmp.did:original-0001</rdf:li></rdf:Bag></photoshop:DocumentAncestors>
<xmpMM:History><rdf:Seq><rdf:li rdf:parseType="Resource"><stEvt:action>saved</stEvt:action>
<stEvt:softwareAgent>Adobe Photoshop 27.0</stEvt:softwareAgent><stEvt:changed>/generative fill</stEvt:changed></rdf:li></rdf:Seq></xmpMM:History>
<xmp:Thumbnails><rdf:Alt><rdf:li rdf:parseType="Resource"><xmpGImg:format>JPEG</xmpGImg:format>
<xmpGImg:image>{b64}</xmpGImg:image></rdf:li></rdf:Alt></xmp:Thumbnails>
</rdf:Description></rdf:RDF></x:xmpmeta>""".encode()


def _exif(miniatura_original: bytes) -> bytes:
    import piexif

    zeroth = {
        piexif.ImageIFD.Make: b"Canon",
        piexif.ImageIFD.Model: b"EOS R6",
        piexif.ImageIFD.Software: b"Adobe Photoshop 27.0 (Generative Fill)",
        piexif.ImageIFD.Artist: b"Fulano de Tal",
    }
    exif = {piexif.ExifIFD.DateTimeOriginal: b"2026:12:20 14:03:11"}
    gps = {
        piexif.GPSIFD.GPSLatitudeRef: b"S",
        piexif.GPSIFD.GPSLatitude: ((23, 1), (33, 1), (1, 1)),
        piexif.GPSIFD.GPSLongitudeRef: b"W",
        piexif.GPSIFD.GPSLongitude: ((46, 1), (38, 1), (2, 1)),
    }
    return piexif.dump(
        {"0th": zeroth, "Exif": exif, "GPS": gps, "1st": {}, "thumbnail": miniatura_original}
    )


def _app13(miniatura_original: bytes) -> bytes:
    """Bloco Photoshop IRB com o recurso 0x040C (miniatura)."""
    corpo = (
        struct.pack(">IIIIIHH", 1, 160, 120, 480, 57600, len(miniatura_original), 24)
        + miniatura_original
    )
    corpo += b"\0" * (len(corpo) % 2)
    irb = b"8BIM" + struct.pack(">H", 0x040C) + b"\0\0" + struct.pack(">I", len(corpo)) + corpo
    dados = b"Photoshop 3.0\0" + irb
    return b"\xff\xed" + struct.pack(">H", len(dados) + 2) + dados


def _inserir_segmentos_jpeg(jpeg: bytes, segmentos: list[bytes]) -> bytes:
    assert jpeg[:2] == b"\xff\xd8"
    return jpeg[:2] + b"".join(segmentos) + jpeg[2:]


def _assinar_c2pa(
    origem: Path, destino: Path, original: Path, mime: str, certs: bytes, chave: bytes
):
    import c2pa
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    privada = serialization.load_pem_private_key(chave, password=None)

    def assinar(dados: bytes) -> bytes:
        return privada.sign(dados, ec.ECDSA(hashes.SHA256()))

    manifesto = {
        "claim_generator_info": [{"name": "Adobe Photoshop", "version": "27.0"}],
        "title": destino.name,
        "format": mime,
        "assertions": [
            {
                "label": "c2pa.actions",
                "data": {
                    "actions": [
                        {"action": "c2pa.opened", "parameters": {"ingredientIds": ["original"]}},
                        {
                            "action": "c2pa.edited",
                            "digitalSourceType": IPTC + "compositeWithTrainedAlgorithmicMedia",
                            "softwareAgent": {"name": "Adobe Firefly Generative Fill"},
                            "description": "Generative fill",
                        },
                    ]
                },
            }
        ],
    }
    contexto = c2pa.Context()
    with c2pa.Signer.from_callback(
        assinar, c2pa.C2paSigningAlg.ES256, certs.decode(), None
    ) as signer:
        with c2pa.Builder(manifesto, contexto) as builder:
            with open(original, "rb") as f:
                builder.add_ingredient(
                    {"title": "original.jpg", "relationship": "parentOf", "label": "original"},
                    "image/jpeg",
                    f,
                )
            builder.sign_file(str(origem), str(destino), signer)


def montar(foto: Path, pasta: Path, pipe, semente: int, certs: bytes, chave: bytes) -> dict:
    """Gera foto_editada.jpg e .png com todos os rastros; devolve o que foi inserido."""
    base = Image.open(foto).convert("RGB")
    base.thumbnail((1024, 1024))
    original_jpg = pasta / f"{foto.stem}_original.jpg"
    base.save(original_jpg, "JPEG", quality=95)
    mini = _miniatura_jpeg(base)

    editada = _editar_regiao(base, pipe, semente)
    editada = D.inserir_trustmark(editada)
    editada = D.inserir_marca_dwt(editada)
    editada = espectro.marcar(editada, BITS_ESPECTRO)
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

    saidas = {}
    # JPEG: EXIF + XMP + APP13 + COM + ICC, depois C2PA.
    buf = io.BytesIO()
    editada.save(
        buf,
        "JPEG",
        quality=95,
        exif=_exif(mini),
        icc_profile=icc,
        comment=b"Edited with Generative Fill (Firefly)",
    )
    xmp = _xmp(mini)
    seg_xmp = (
        b"\xff\xe1" + struct.pack(">H", len(xmp) + 31) + b"http://ns.adobe.com/xap/1.0/\0" + xmp
    )
    jpeg = _inserir_segmentos_jpeg(buf.getvalue(), [seg_xmp, _app13(mini)])
    tmp = pasta / f"{foto.stem}_sem_c2pa.jpg"
    tmp.write_bytes(jpeg)
    saidas["jpg"] = pasta / f"{foto.stem}_editada.jpg"
    _assinar_c2pa(tmp, saidas["jpg"], original_jpg, "image/jpeg", certs, chave)
    tmp.unlink()

    # PNG: eXIf + iTXt XMP + tEXt + iCCP, depois C2PA (caBX).
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp", xmp.decode())
    info.add_text("Software", "Adobe Photoshop 27.0 (Generative Fill)")
    info.add_text("Comment", "Edited with Generative Fill (Firefly)")
    tmp = pasta / f"{foto.stem}_sem_c2pa.png"
    editada.save(tmp, "PNG", pnginfo=info, exif=_exif(mini), icc_profile=icc)
    saidas["png"] = pasta / f"{foto.stem}_editada.png"
    _assinar_c2pa(tmp, saidas["png"], original_jpg, "image/png", certs, chave)
    tmp.unlink()
    original_jpg.unlink()
    return saidas


def _blocos(dados: bytes) -> list[str]:
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        i, nomes = 8, []
        while i + 8 <= len(dados):
            n = struct.unpack(">I", dados[i : i + 4])[0]
            nomes.append(dados[i + 4 : i + 8].decode("latin-1"))
            i += 12 + n
        return nomes
    if dados[:2] == b"\xff\xd8":
        i, nomes = 2, []
        while i + 4 <= len(dados) and dados[i] == 0xFF:
            m = dados[i + 1]
            if m == 0xDA:
                nomes.append("SOS")
                break
            n = struct.unpack(">H", dados[i + 2 : i + 4])[0]
            nomes.append(f"FF{m:02X}")
            i += 2 + n
        return nomes
    return ["?"]


def conferir(arquivo: Path, mime: str) -> dict:
    """Conferência independente de um arquivo (entrada ou saída)."""
    dados = arquivo.read_bytes()
    img = Image.open(io.BytesIO(dados))
    img.load()
    c2pa = D.c2pa_bytes(dados, mime)
    achou = sorted({a.decode() for a in ASSINATURAS if a in dados})
    rgb = img.convert("RGB")
    tm = D.medir_trustmark(rgb)["estado"]
    dwt = D.medir_dwt(rgb)
    bits = espectro.ler(rgb, len(BITS_ESPECTRO))
    acerto_esp = float(np.mean(np.array(bits) == np.array(BITS_ESPECTRO)) * 100)
    return {
        "arquivo": arquivo.name,
        "tamanho": len(dados),
        "blocos": _blocos(dados),
        "c2pa": c2pa.get("c2pa"),
        "assinaturas_encontradas": achou,
        "exif": bool(img.getexif()),
        "xmp": bool(img.info.get("xmp") or img.info.get("XML:com.adobe.xmp")),
        "icc": bool(img.info.get("icc_profile")),
        "texto_png": sorted(k for k in img.info if k not in {"dpi", "gamma", "srgb"}),
        "trustmark": tm,
        "dwt_bits_pct": dwt.get("bits_ok_pct"),
        "dwt": dwt["estado"],
        "espectro_bits_pct": round(acerto_esp, 2),
        "espectro": "detectado" if acerto_esp >= 85 or acerto_esp <= 15 else "nao_detectado",
    }


def limpo(r: dict) -> bool:
    return (
        not r["c2pa"]
        and not r["assinaturas_encontradas"]
        and not r["exif"]
        and not r["xmp"]
        and not r["icc"]
        and not r["texto_png"]
        and r["trustmark"] == "nao_detectado"
        and r["dwt"] == "nao_detectado"
        and r["espectro"] == "nao_detectado"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("fotos", type=Path, help="Pasta com fotos reais (PNG/JPEG)")
    ap.add_argument("saida", type=Path)
    ap.add_argument("--limite", type=int, default=6)
    ap.add_argument("--modo", choices=["completo", "rapido", "ambos"], default="ambos")
    a = ap.parse_args()
    import torch
    from diffusers import AutoPipelineForImage2Image

    a.saida.mkdir(parents=True, exist_ok=False)
    entrada = a.saida / "entrada"
    entrada.mkdir()
    with tempfile.TemporaryDirectory() as t:
        certs, chave = _baixar_certificados(Path(t))
        pipe = AutoPipelineForImage2Image.from_pretrained(
            "stabilityai/sd-turbo", torch_dtype=torch.float16, variant="fp16"
        ).to("cuda")
        pipe.set_progress_bar_config(disable=True)
        fotos = sorted(
            p for p in a.fotos.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg"}
        )
        for i, f in enumerate(fotos[: a.limite]):
            montar(f, entrada, pipe, 1000 + i, certs, chave)
        del pipe
        torch.cuda.empty_cache()

    modos = {"completo": ["--completo"], "rapido": ["--etapas", "metadados"]}
    escolhidos = list(modos) if a.modo == "ambos" else [a.modo]
    relatorio = {"entrada": [], "modos": {}}
    for f in sorted(entrada.iterdir()):
        relatorio["entrada"].append(
            conferir(f, "image/png" if f.suffix == ".png" else "image/jpeg")
        )
    for modo in escolhidos:
        destino = a.saida / modo
        env = {**os.environ}
        subprocess.run(
            [sys.executable, "-m", "semrastro.cli", str(entrada), str(destino), *modos[modo]],
            check=True,
            env=env,
        )
        linhas = []
        for f in sorted(destino.iterdir()):
            if f.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                continue
            r = conferir(f, "image/png" if f.suffix == ".png" else "image/jpeg")
            r["limpo"] = limpo(r)
            linhas.append(r)
        relatorio["modos"][modo] = {
            "arquivos": len(linhas),
            "totalmente_limpos": sum(r["limpo"] for r in linhas),
            "linhas": linhas,
        }
    (a.saida / "resultado.json").write_text(json.dumps(relatorio, indent=1, ensure_ascii=False))
    ent = relatorio["entrada"]
    print(
        f"entrada: {len(ent)} arquivos; C2PA {sum(bool(r['c2pa']) for r in ent)}, "
        f"TrustMark {sum(r['trustmark'] == 'detectado' for r in ent)}, "
        f"DWT {sum(r['dwt'] == 'detectado' for r in ent)}, "
        f"espectral {sum(r['espectro'] == 'detectado' for r in ent)}"
    )
    for modo, m in relatorio["modos"].items():
        ls = m["linhas"]
        print(
            f"{modo}: {m['totalmente_limpos']}/{m['arquivos']} totalmente limpos; "
            f"C2PA {sum(bool(r['c2pa']) for r in ls)}, assinaturas {sum(bool(r['assinaturas_encontradas']) for r in ls)}, "
            f"TrustMark {sum(r['trustmark'] == 'detectado' for r in ls)}, DWT {sum(r['dwt'] == 'detectado' for r in ls)}, "
            f"espectral {sum(r['espectro'] == 'detectado' for r in ls)}"
        )


if __name__ == "__main__":
    main()
