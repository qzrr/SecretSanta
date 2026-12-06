FROM ghcr.io/astral-sh/uv:0.11.8 AS uv

FROM python:3.14-slim AS build
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-dev

FROM python:3.14-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN groupadd --system santa && useradd --system --gid santa santa
COPY --from=build /app/.venv /app/.venv
COPY main.py alembic.ini ./
COPY santa/ santa/
COPY migrations/ migrations/
USER santa
CMD ["sh", "-c", "alembic upgrade head && exec python main.py"]
