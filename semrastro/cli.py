"""Processa um arquivo ou lote em um diretório de saída vazio e separado."""

import argparse
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image

from .arquivos import publicar, publicar_json
from .imagens import EXTENSOES, FORMATOS
from .pipeline import COMPLETO, executar, parametros_modelo, planejar


def planejar_lote(entrada, saida):
    if entrada.is_symlink() or saida.is_symlink():
        raise ValueError("Use caminhos reais, sem links simbólicos")
    entrada = entrada.resolve(strict=True)
    saida = saida.resolve()
    if entrada.is_relative_to(saida) or saida.is_relative_to(entrada):
        raise ValueError("Entrada e saída devem ser separadas e não sobrepostas")
    if saida.exists() and (not saida.is_dir() or any(saida.iterdir())):
        raise ValueError("Use uma pasta de saída nova ou vazia")
    lote = []
    ignorados = []
    pasta = entrada.is_dir()
    base = entrada if pasta else entrada.parent
    itens = sorted(entrada.rglob("*")) if pasta else [entrada]
    destinos = set()
    for f in itens:
        rel = f.relative_to(base)
        if f.is_symlink() or not f.is_file() or (pasta and f.suffix.lower() not in EXTENSOES):
            if f.is_symlink() or not f.is_dir():
                ignorados.append(str(rel))
            continue
        nome = rel if rel.suffix == ".png" else rel.with_name(rel.name + ".png")
        # Também evita conflitos entre diretórios e arquivos de saída.
        if (
            nome.parts[0] in {"relatorio.json", "resumo.json"}
            or nome in destinos
            or (pasta and (base / nome).is_dir())
        ):
            raise ValueError(f"Destino ambíguo: {nome}")
        destinos.add(nome)
        lote.append((f, str(rel), nome))
    return saida, lote, ignorados


def linha_c2pa(rel: dict) -> str | None:
    """Resumo curto do C2PA do arquivo original e do que aconteceu com ele na saída."""
    prov = rel.get("proveniencia_original")
    if not prov:
        return None
    if prov["estado"] == "nao_detectado":
        return "C2PA original: ausente"
    if prov["estado"] == "erro":
        return "C2PA original: não foi possível ler"
    if prov["estado"] == "invalido":
        origem = "manifesto inválido"
    else:
        origem = prov.get("assinante") or "assinante desconhecido"
        if prov.get("tipo_fonte"):
            origem += f" ({prov['tipo_fonte']})"
    final = rel.get("arquivo_final", {}).get("c2pa", {}).get("estado")
    destino = "removido" if final == "nao_detectado" else f"saída {final or 'sem leitura'}"
    return f"C2PA original: {origem} -> {destino}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("entrada", type=Path)
    ap.add_argument("saida", type=Path)
    ap.add_argument("--modelo", help="Identificador com revisão cadastrada no servidor")
    ap.add_argument(
        "--novo-lote", action="store_true", help="Cria subpasta exclusiva sob a pasta de saída"
    )
    modos = ap.add_mutually_exclusive_group()
    modos.add_argument(
        "--etapas", help="Nomes separados por vírgula. Padrão: ruido_camera,metadados"
    )
    modos.add_argument(
        "--completo",
        action="store_true",
        help="Regenerar sem consultar marcas e medir LPIPS e SSIM",
    )
    args = ap.parse_args()
    etapas = COMPLETO if args.completo else args.etapas
    try:
        params = parametros_modelo(etapas, args.modelo)
        plano = planejar(etapas, params)
        if args.novo_lote:
            from uuid import uuid4

            if args.saida.is_symlink():
                raise ValueError("Use uma pasta de saída real, sem link simbólico")
            args.saida = args.saida / ("lote-" + uuid4().hex[:12])
            print(f"Saída: {args.saida}")
        saida, lote, ignorados = planejar_lote(args.entrada, args.saida)
        saida.mkdir(parents=True, exist_ok=not args.novo_lote)
        itens = {}
        resumo = {
            "ordem": [x.nome for x in plano],
            "processados": 0,
            "erros": 0,
            "pendencias": 0,
            "sem_confirmacao": 0,
            "ignorados": ignorados,
        }
        for origem, nome, destino in lote:
            try:
                dados = origem.read_bytes()
                with Image.open(BytesIO(dados), formats=FORMATOS) as imagem:
                    resultado = executar(imagem, etapas, params, dados_originais=dados)
                rel = resultado.relatorio
                publicar(saida / destino, resultado.png)
            except Exception as erro:
                # Uma falha do decodificador ou de um modelo não invalida os outros itens.
                resumo["erros"] += 1
                itens[nome] = {
                    "estado": "erro",
                    "tipo": type(erro).__name__,
                    "motivo": str(erro),
                    "saida": None,
                }
                print(f"{nome}: {erro}", file=sys.stderr)
                continue
            itens[nome] = {**rel, "saida": str(destino)}
            resumo["processados"] += 1
            if rel["estado"] == "processado_sem_confirmacao":
                resumo["sem_confirmacao"] += 1
            elif rel["estado"] != "ok":
                resumo["pendencias"] += 1
            print(
                f"{nome} -> {destino} | SSIM {rel['qualidade']['ssim']} | LPIPS {rel['qualidade'].get('lpips', '-')} | estrutura PNG validada | TrustMark {rel['trustmark_final']['estado']} | DWT {rel['dwt_final']['estado']} | {rel['estado']}"
            )
            if c2pa_linha := linha_c2pa(rel):
                print(f"  {c2pa_linha}")
        publicar_json(saida / "relatorio.json", itens)
        publicar_json(saida / "resumo.json", resumo)
    except (ValueError, OSError) as exc:
        print(f"Falha: {exc}", file=sys.stderr)
        return 2
    if not lote:
        print("Nenhum arquivo compatível", file=sys.stderr)
        return 2
    if resumo["erros"]:
        return 1
    return 3 if resumo["pendencias"] else 0


if __name__ == "__main__":
    sys.exit(main())
