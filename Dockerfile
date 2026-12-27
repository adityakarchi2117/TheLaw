# Multi-stage hardened container for TheLaw API & Streamlit UI
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.txt .
# Install CPU-only PyTorch first to avoid ~2 GB CUDA wheels and cut build time
RUN pip install --prefix=/install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --prefix=/install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
    && pip install --prefix=/install --no-cache-dir -r requirements.txt \
    fastapi==0.141.1 uvicorn==0.52.1 python-multipart==0.0.32 argon2-cffi==25.1.0 pyjwt==2.13.0 cryptography==50.0.0 httpx==0.28.1

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/thelaw

# Patch OS base packages and create dedicated non-root user
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 thelaw \
    && useradd --system --uid 10001 --gid thelaw --create-home thelaw

WORKDIR /app
COPY --from=builder /install /usr/local
COPY --chown=thelaw:thelaw src/ ./src/
COPY --chown=thelaw:thelaw eval/ ./eval/
COPY --chown=thelaw:thelaw streamlit_app.py ./streamlit_app.py
COPY --chown=thelaw:thelaw .streamlit/ ./.streamlit/

RUN mkdir -p /app/data/encrypted_docs && chown -R thelaw:thelaw /app/data

USER 10001:10001
EXPOSE 8000 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "src.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
