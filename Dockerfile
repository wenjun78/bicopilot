# Stage 1: build the React UI
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --silent
COPY web ./
RUN npm run build

# Stage 2: API + built UI
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 HOST=0.0.0.0 PORT=8080 BICOPILOT_ROOT=/srv
WORKDIR /srv
COPY pyproject.toml ./
COPY src ./src
# The `trace` extra ships Langfuse so the deployed service can trace; it stays idle unless the keys are set.
# The `redis` extra is the client behind CACHE_URL=redis://...; without it the API falls back to an
# in-process cache, which replicas cannot share.
RUN pip install --no-cache-dir ".[trace,redis]"
COPY admin ./admin
COPY semantic ./semantic
COPY data/schema.sql data/build_olist.py ./data/
COPY data/raw/olist.zip ./data/raw/olist.zip
COPY eval ./eval
COPY --from=web /web/dist ./web/dist
RUN pip install --no-cache-dir pandas && python data/build_olist.py && rm -rf data/raw/olist \
    && useradd --create-home --uid 10001 copilot && chown -R copilot /srv
USER copilot
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8080\")}/healthz', timeout=4)"
CMD ["python", "-m", "bicopilot"]
