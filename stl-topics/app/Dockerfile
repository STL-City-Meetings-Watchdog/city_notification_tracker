FROM python:3.14.5-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN curl -LsSf https://astral.sh/uv/install.sh | UV_UNMANAGED_INSTALL="/usr/local/bin" sh
COPY pyproject.toml uv.lock *.py .
COPY templates templates
COPY migrations migrations
RUN uv sync --frozen
EXPOSE 8000
# One worker: SQLite wants a single writer, and the scraper will live in-process.
CMD ["uv", "run", "gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--timeout", "120", "main:app"]
