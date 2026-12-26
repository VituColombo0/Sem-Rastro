"""Limpa metadados e proveniência (C2PA) de vídeo, áudio, PDF e documentos Office.

ENTRADA é um arquivo ou uma pasta (percorrida recursivamente; o tipo é reconhecido pelo
conteúdo). SAIDA é uma pasta nova ou vazia, fora da entrada: nada é sobrescrito. Os
arquivos limpos mantêm o nome e a estrutura de pastas, exceto quando o nome indica um
gerador de IA (vira arquivo-0001.ext). SAIDA/relatorio.json lista, para cada um, os campos
removidos e o que sobrou na releitura; ele guarda os nomes originais: não o distribua.
"""

import argparse
import sys
from pathlib import Path

from .arquivos import publicar_json
from .cli import indicio_ia
from .outros_formatos import detectar_tipo, limpar_arquivo

RELATORIO = "relatorio.json"


def nomear(relativos, prefixo: str, neutros: bool = False) -> list[Path]:
    """Nome de saída de cada arquivo do lote, na mesma ordem.

    Mantém o caminho relativo, exceto se ele indicar um gerador de IA: aí a parte que
    indica é trocada (arquivo por ``prefixo-0001.ext``, pasta por ``pasta-0001``). Com
    ``neutros``, todos viram ``prefixo-0001.ext`` na raiz da saída.
    """
    relativos = [Path(r) for r in relativos]
    if neutros:
        return [Path(f"{prefixo}-{i:04d}{r.suffix}") for i, r in enumerate(relativos, 1)]
    ocupados = {str(r).lower() for r in relativos}
    pastas, saida = {}, []
    for i, rel in enumerate(relativos, 1):
        partes = []
        for n, parte in enumerate(rel.parts[:-1], 1):
            original = Path(*rel.parts[:n])
            if indicio_ia(parte):
                parte = pastas.setdefault(original, f"pasta-{len(pastas) + 1:04d}")
            partes.append(parte)
        nome = rel.name
        if indicio_ia(nome):
            nome = f"{prefixo}-{i:04d}{rel.suffix}"
        novo = Path(*partes, nome)
        if novo != rel:
            k = i
            while str(novo).lower() in ocupados:
                k += len(relativos)
                novo = Path(*partes, f"{prefixo}-{k:04d}{rel.suffix}")
            ocupados.add(str(novo).lower())
        saida.append(novo)
    return saida


def planejar(entrada: Path, saida: Path):
    """Lista (origem, caminho relativo) a limpar e os itens ignorados."""
    if entrada.is_symlink() or saida.is_symlink():
        raise ValueError("Use caminhos reais, sem links simbólicos")
    entrada = entrada.resolve(strict=True)
    saida = saida.resolve()
    if entrada.is_relative_to(saida) or saida.is_relative_to(entrada):
        raise ValueError("Entrada e saída devem ser separadas (a saída não pode ficar dentro)")
    if saida.exists() and (not saida.is_dir() or any(saida.iterdir())):
        raise ValueError("Use uma pasta de saída nova ou vazia")
    pasta = entrada.is_dir()
    base = entrada if pasta else entrada.parent
    itens = sorted(entrada.rglob("*")) if pasta else [entrada]
    lote, ignorados = [], []
    for f in itens:
        rel = f.relative_to(base)
        if f.is_symlink() or not f.is_file():
            if f.is_symlink():
                ignorados.append(str(rel))
            continue
        try:
            tipo = detectar_tipo(f)
        except OSError:
            tipo = None
        if tipo is None:
            if not pasta:
                raise ValueError("Formato não suportado: use vídeo, áudio, PDF, DOCX, XLSX ou PPTX")
            ignorados.append(str(rel))
            continue
        if rel.parts[0] == RELATORIO:
            raise ValueError(f"Destino ambíguo: {rel}")
        lote.append((f, rel))
    return saida, lote, ignorados


def _sem_caminhos_absolutos(msg: str, origem: Path, destino: Path, saida: Path, rel) -> str:
    """O relatório só leva caminhos relativos, também nas mensagens de erro."""
    for absoluto, curto in ((origem, rel), (destino, rel), (saida, "SAIDA")):
        msg = msg.replace(str(absoluto), str(curto))
    return msg


def _imprimivel(texto) -> str:
    """Texto seguro para o terminal: caracteres de controle viram escapes visíveis.

    Nomes de arquivo e etiquetas (título, encoder...) vêm do arquivo de terceiros; um
    ESC impresso cru deixaria o arquivo mandar sequências de controle para o terminal.
    """
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in str(texto)
    )


def _linha(rel, rel_dict):
    estado = "OK" if rel_dict["ok"] else "RESTOU"
    partes = [
        f"{estado:6} {_imprimivel(rel)}",
        f"[{rel_dict['tipo']}]",
        f"removidos={len(rel_dict['removidos'])}",
        f"restantes={len(rel_dict['restantes'])}",
    ]
    if rel_dict.get("c2pa_antes") and not rel_dict.get("c2pa_depois"):
        partes.append("C2PA removido")
    if rel_dict["restantes"]:
        partes.append("(" + _imprimivel("; ".join(rel_dict["restantes"][:3])) + ")")
    return " ".join(partes)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="semrastro-meta", description=__doc__)
    ap.add_argument("entrada", type=Path, help="Arquivo ou pasta")
    ap.add_argument("saida", type=Path, help="Pasta nova ou vazia")
    ap.add_argument(
        "--recodificar",
        action="store_true",
        help="Recodifica vídeo/áudio em vez de só remuxar (mais lento, perde qualidade)",
    )
    ap.add_argument(
        "--manter-sei",
        action="store_true",
        help="Não remove as unidades SEI de H.264/HEVC (inclui dados HDR)",
    )
    ap.add_argument(
        "--manter-legendas",
        action="store_true",
        help="Mantém as faixas de legenda (podem conter GPS e dados da câmera)",
    )
    ap.add_argument(
        "--nomes-neutros",
        action="store_true",
        help="Todas as saídas viram arquivo-0001.ext, sem os nomes e as pastas originais",
    )
    ap.add_argument(
        "--com-valores",
        action="store_true",
        help="Grava no relatório também o conteúdo removido (autor, GPS...), não só os campos",
    )
    args = ap.parse_args(argv)
    try:
        saida, lote, ignorados = planejar(args.entrada, args.saida)
        saida.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as exc:
        print(f"Erro: {_imprimivel(exc)}", file=sys.stderr)
        return 2
    arquivos = {}
    falhas = 0
    nomes = nomear([rel for _, rel in lote], "arquivo", args.nomes_neutros)
    for (origem, rel), nome in zip(lote, nomes, strict=True):
        try:
            (saida / nome).parent.mkdir(parents=True, exist_ok=True)
            r = limpar_arquivo(
                origem,
                saida / nome,
                recodificar=args.recodificar,
                remover_sei=not args.manter_sei,
                manter_legendas=args.manter_legendas,
                valores=args.com_valores,
            )
        except Exception as exc:  # noqa: BLE001 - um arquivo ruim não interrompe o lote
            falhas += 1
            msg = _sem_caminhos_absolutos(str(exc), origem, saida / nome, saida, rel)
            arquivos[str(rel)] = {"ok": False, "erro": f"{type(exc).__name__}: {msg}"}
            print(f"ERRO   {_imprimivel(rel)}: {_imprimivel(msg)}")
            continue
        arquivos[str(rel)] = {"saida": str(nome), **r}
        falhas += not r["ok"]
        print(_linha(rel, r))
        if nome != rel:
            print(f"       nome trocado: {_imprimivel(rel)} -> {nome}")
    for rel in ignorados:
        print(f"IGNORADO {_imprimivel(rel)}")
    resumo = {
        "total": len(lote),
        "ok": sum(1 for r in arquivos.values() if r.get("ok")),
        "com_restos": sum(1 for r in arquivos.values() if "erro" not in r and not r["ok"]),
        "erros": sum(1 for r in arquivos.values() if "erro" in r),
        "ignorados": len(ignorados),
    }
    publicar_json(
        saida / RELATORIO, {"resumo": resumo, "arquivos": arquivos, "ignorados": ignorados}
    )
    destino = _imprimivel(saida / RELATORIO)
    print(f"{resumo['ok']}/{resumo['total']} limpos sem restos; relatório em {destino}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
