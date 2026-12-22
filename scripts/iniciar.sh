#!/usr/bin/env sh
# Sem-Rastro: prepara o ambiente (só na primeira vez) e abre a página no navegador.
#
# Uso:  sh scripts/iniciar.sh [--leve] [--reinstalar] [opções do semrastro-app]
#   --leve        instala só a API (sem PyTorch). Limpa metadados, C2PA e ruído de câmera,
#                 mas não tem o modo completo (regeneração com IA). Baixa bem menos.
#   --reinstalar  refaz o ambiente mesmo que já esteja pronto.
#   Demais opções vão para o semrastro-app (ex.: --porta 8080, --sem-navegador).
#
# Não pede sudo: o uv e o Python ficam na pasta do usuário e as bibliotecas em .venv/.
set -eu

RAIZ=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$RAIZ"

EXTRAS="${SEMRASTRO_EXTRAS:-api completo}"
REINSTALAR=0
for arg in "$@"; do
    case "$arg" in
        --leve) EXTRAS="api" ;;
        --reinstalar) REINSTALAR=1 ;;
    esac
done
# Tira as opções do script e deixa só as do semrastro-app.
n=$#
while [ "$n" -gt 0 ]; do
    arg=$1
    shift
    case "$arg" in
        --leve | --reinstalar) ;;
        *) set -- "$@" "$arg" ;;
    esac
    n=$((n - 1))
done

# 1. uv (gerenciador de Python e pacotes da Astral), instalado na pasta do usuário.
PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export PATH
if ! command -v uv >/dev/null 2>&1; then
    echo "==> Instalando o uv (https://astral.sh/uv) na sua pasta de usuário..."
    # Instalador oficial da Astral, versão fixa, só por HTTPS (também nos redirecionamentos).
    # Baixa inteiro antes de rodar: download cortado no meio não executa pela metade.
    UV_INSTALADOR="https://astral.sh/uv/${UV_VERSAO:-0.13.15}/install.sh"
    instalador=$(mktemp)
    if command -v curl >/dev/null 2>&1; then
        curl --proto '=https' --tlsv1.2 -LsSf "$UV_INSTALADOR" -o "$instalador"
    elif command -v wget >/dev/null 2>&1; then
        wget --https-only --secure-protocol=TLSv1_2 -qO "$instalador" "$UV_INSTALADOR"
    else
        echo "Preciso de curl ou wget para instalar o uv." >&2
        exit 1
    fi
    sh "$instalador"
    rm -f "$instalador"
fi
if ! command -v uv >/dev/null 2>&1; then
    echo "O uv foi instalado, mas não está no PATH. Abra um terminal novo e rode de novo." >&2
    exit 1
fi

# 2. GPU: o modo completo usa CUDA se houver placa NVIDIA.
case "$EXTRAS" in
    *completo*)
        if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
            echo "==> GPU NVIDIA encontrada: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -n 1)"
        elif [ "$(uname -s)" = "Darwin" ]; then
            echo "==> macOS: sem CUDA. O modo completo usa a GPU da Apple (MPS) se houver, senão a CPU."
        else
            echo "==> Aviso: nenhuma GPU NVIDIA encontrada (nvidia-smi ausente ou sem placa)."
            echo "    A limpeza de metadados funciona normalmente; o modo completo vai rodar na CPU (lento)."
            echo "    Para instalar sem PyTorch, use: sh scripts/iniciar.sh --leve"
        fi
        ;;
esac

# 3. Ambiente: uv sync a partir do uv.lock, só quando algo mudou.
ASSINATURA="extras=$EXTRAS lock=$(cksum < uv.lock | cut -d" " -f1) proj=$(cksum < pyproject.toml | cut -d" " -f1)"
MARCA=".venv/.semrastro-instalado"
if [ "$REINSTALAR" = 1 ] || [ ! -x .venv/bin/semrastro-app ] || [ ! -f "$MARCA" ] \
    || [ "$(cat "$MARCA")" != "$ASSINATURA" ]; then
    echo "==> Preparando o ambiente (extras: $EXTRAS). Na primeira vez isso pode levar vários minutos."
    EXTRAS_ARGS=""
    for e in $EXTRAS; do EXTRAS_ARGS="$EXTRAS_ARGS --extra $e"; done
    # shellcheck disable=SC2086
    uv sync --frozen --no-dev --python 3.12 $EXTRAS_ARGS
    printf "%s\n" "$ASSINATURA" > "$MARCA"
else
    echo "==> Ambiente pronto (extras: $EXTRAS)."
fi

# 4. Abre o Sem-Rastro.
exec .venv/bin/semrastro-app "$@"
