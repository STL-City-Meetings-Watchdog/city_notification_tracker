FROM python:3.14.5-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN curl -LsSf https://astral.sh/uv/install.sh | UV_UNMANAGED_INSTALL="/usr/local/bin" sh
COPY pyproject.toml uv.lock ./
COPY shared shared
COPY migrator migrator
COPY web web
COPY scraper scraper
COPY notifier notifier
COPY migrations migrations
RUN uv sync --frozen
EXPOSE 8000
# No CMD: one image, several processes. docker-compose.yml supplies each service's command.
