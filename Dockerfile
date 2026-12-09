FROM node:20-bookworm-slim AS node-runtime

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

COPY --from=node-runtime /usr/local/ /usr/local/

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY integrations/egypt-price-scraper/package.json \
     integrations/egypt-price-scraper/package-lock.json \
     ./integrations/egypt-price-scraper/

RUN cd /app/integrations/egypt-price-scraper && npm ci

COPY integrations/egypt-price-scraper/src \
     ./integrations/egypt-price-scraper/src

COPY src ./src
COPY frontend ./frontend
COPY data ./data
COPY scripts ./scripts
COPY tests ./tests
COPY README.md ./README.md

RUN mkdir -p /app/data /app/outputs

EXPOSE 8000 8501
