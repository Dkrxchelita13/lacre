FROM python:3.12-slim

LABEL org.opencontainers.image.title="Lacre"
LABEL org.opencontainers.image.description="Boveda criptografica de entrega condicional"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

RUN groupadd --system lacre \
    && useradd \
        --system \
        --gid lacre \
        --create-home \
        --shell /usr/sbin/nologin \
        lacre

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt

RUN python -m pip install \
    --no-cache-dir \
    -r /app/requirements.txt

COPY --chown=root:root app/ /app/app/

RUN mkdir -p \
        /app/storage/vault \
        /app/storage/previews \
    && chown -R lacre:lacre /app/storage \
    && chmod 700 \
        /app/storage \
        /app/storage/vault \
        /app/storage/previews \
    && chmod -R go-w /app/app

USER lacre

EXPOSE 8000

STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/health', timeout=3)" || exit 1

CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]