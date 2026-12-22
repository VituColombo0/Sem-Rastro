# syntax=docker/dockerfile:1
# Sem-Rastro em contêiner. Construir:
#   docker build -t semrastro .                                        (leve: API, sem PyTorch)
#   docker build -t semrastro-gpu --build-arg EXTRAS="api completo" .  (modo completo)
# Rodar:
#   docker run --rm -p 127.0.0.1:8000:8000 -e SEMRASTRO_TOKEN=seu-token semrastro
#   Sem SEMRASTRO_TOKEN, um token é gerado e mostrado no log a cada início.
#   Com GPU (NVIDIA Container Toolkit): docker run --gpus all ... semrastro-gpu
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /uvx /usr/local/bin/

ARG EXTRAS="api"
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/home/semrastro/.cache/huggingface

# O OpenCV do modo completo precisa destas bibliotecas do sistema.
RUN case "$EXTRAS" in *completo*) \
        apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
        && rm -rf /var/lib/apt/lists/* ;; \
    esac \
    && useradd --create-home --uid 1000 semrastro

WORKDIR /app
# Dependências primeiro: a camada é reaproveitada enquanto o uv.lock não muda.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project \
        $(for e in $EXTRAS; do printf -- "--extra %s " "$e"; done)
COPY semrastro ./semrastro
# O TrustMark baixa os pesos na primeira leitura para dentro da própria pasta do pacote
# (site-packages/trustmark/models), então ela precisa ser gravável pelo usuário do serviço.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev $(for e in $EXTRAS; do printf -- "--extra %s " "$e"; done) \
    && for d in /opt/venv/lib/python*/site-packages/trustmark/models; do \
        if [ -d "$d" ]; then chown -R semrastro:semrastro "$d"; fi; \
    done

COPY --chmod=755 <<'SH' /usr/local/bin/semrastro-servidor
#!/bin/sh
# Fora do localhost a API exige SEMRASTRO_TOKEN (cabeçalho "Authorization: Bearer ...").
if [ -z "${SEMRASTRO_TOKEN:-}" ]; then
    SEMRASTRO_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(18))")
    export SEMRASTRO_TOKEN
    echo "SEMRASTRO_TOKEN não definido. Token desta execução: $SEMRASTRO_TOKEN"
    echo "Cole esse token no campo 'Token' da página."
fi
exec uvicorn semrastro.api:app --host 0.0.0.0 --port 8000 "$@"
SH

USER semrastro
RUN mkdir -p "$HF_HOME"
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/plugins', timeout=4).status != 200)"]
CMD ["semrastro-servidor"]
