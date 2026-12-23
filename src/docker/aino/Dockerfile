# syntax=docker/dockerfile:1
FROM node:24-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ .
RUN WEB_OUT_DIR=/dist npm run build

FROM ghcr.io/astral-sh/uv:0.6.14-python3.10-bookworm

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    libavif-dev pkg-config \
    libjpeg-dev \
    gcc unzip zip \
    python3-dev \
    libxml2-dev \
    libxslt1-dev \
    libffi-dev \
    curl \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Some packages are hundreds of megabytes: allow a slow connection to finish them.
ENV UV_HTTP_TIMEOUT=1800 UV_CONCURRENT_DOWNLOADS=3

# The CPU build of PyTorch first: the default one brings gigabytes of GPU libraries.
# docker-compose.gpu.yml asks for the GPU build, for the worker only.
ARG TORCH_BUILD=cpu
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/${TORCH_BUILD} --system

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install -r requirements.txt --system

# Copy application code and the built web UI
COPY app/ .
COPY --from=web /dist /app/web

ENV PYTHONPATH=/app
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Create alembic directory if not exists
RUN mkdir -p /app/db/sql/

# Copy entrypoint script
COPY docker/aino/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Create non-root user for security. /app/data must exist and belong to it: an empty
# volume mounted there takes its owner from the image.
RUN mkdir -p /app/data && useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

# Expose port
EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--proxy-headers"]
