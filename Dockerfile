FROM python:3.11-slim
WORKDIR /app
# No model key is baked in. LLM_API_KEY / OPENROUTER_API_KEY are read at run time; without one the platform
# uses its deterministic offline report provider behind the same gateway.
ENV PYTHONUNBUFFERED=1 PORT=8000 EMBEDDER=fast FASTEMBED_CACHE_PATH=/models CONCORD_DATA=/var/concord PYTHONPATH=/app/src

COPY requirements.txt requirements-fast.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Prefetch the small ONNX embedder at build time; if it cannot be fetched, index with the hash embedder instead.
RUN (pip install --no-cache-dir -r requirements-fast.txt && python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')") \
    || (echo "fastembed unavailable: falling back to hash embedder" && echo hash > /tmp/embedder)

COPY src ./src
COPY scripts ./scripts
COPY golden ./golden
COPY components.lock.json ./
RUN if [ -f /tmp/embedder ]; then EMBEDDER=hash python scripts/build_index.py; else python scripts/build_index.py; fi
RUN useradd -m app && mkdir -p /var/concord /models && chown -R app /app /var/concord /models
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/health')"
CMD ["sh", "-c", "uvicorn concord.api:app_factory --factory --host 0.0.0.0 --port ${PORT}"]
