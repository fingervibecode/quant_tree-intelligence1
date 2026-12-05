# QUANT TREE INTELLIGENCE API (FastAPI + background scheduler)
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libgomp is needed by LightGBM / XGBoost
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
# Editable install keeps the code at /app (so data paths resolve to /app/data) while installing dependencies.
RUN pip install -e .

# Run as an unprivileged user; data (SQLite fallback + model bundles) lives in a volume.
RUN useradd --create-home --uid 10001 qti && mkdir -p /app/data && chown -R qti /app/data
USER qti
ENV QTI_MODEL_DIR=/app/data/models
VOLUME ["/app/data"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# PORT is provided by most PaaS hosts (Render, Railway, Fly); defaults to 8000.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
