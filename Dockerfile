# Multi-stage hardened container for TheLaw FastAPI adapter (api_adapter)
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.txt .
# Use a dedicated venv so subsequent pip installs see torch+cpu and never pull CUDA wheels
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN python -m pip install --no-cache-dir --upgrade setuptools "wheel>=0.46.2" "jaraco.context>=6.1.0" \
    && python -m pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu torch \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -c "import torch; assert '+cpu' in torch.__version__, f'Expected CPU torch, got {torch.__version__}'; print('Verified:', torch.__version__)"

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOME=/home/thelaw \
    HF_HOME=/home/thelaw/.cache/huggingface \
    PORT=8000 \
    SECURITY_DB_PATH=/app/storage/security.db \
    LOCAL_STORAGE_DIR=/app/storage/encrypted_docs

# Patch OS base packages and create dedicated non-root user (UID 1000 matches Hugging Face Spaces)
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 1000 thelaw \
    && useradd --system --uid 1000 --gid thelaw --create-home thelaw

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv

# Application code, evaluation harness guards, model metadata/weights, and legal corpus/index
COPY --chown=thelaw:thelaw src/ ./src/
COPY --chown=thelaw:thelaw api_adapter/ ./api_adapter/
COPY --chown=thelaw:thelaw eval/ ./eval/
COPY --chown=thelaw:thelaw models/ ./models/
COPY --chown=thelaw:thelaw data/legal_corpus/ ./data/legal_corpus/
COPY --chown=thelaw:thelaw data/law_index/ ./data/law_index/
COPY --chown=thelaw:thelaw streamlit_app.py ./streamlit_app.py
COPY --chown=thelaw:thelaw .streamlit/ ./.streamlit/

RUN mkdir -p /app/storage/encrypted_docs /home/thelaw/.cache/huggingface \
    && chown -R thelaw:thelaw /app/storage /app/data /home/thelaw

USER 1000:1000
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; p = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{p}/health', timeout=3)" || exit 1

CMD ["sh", "-c", "exec uvicorn api_adapter.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
