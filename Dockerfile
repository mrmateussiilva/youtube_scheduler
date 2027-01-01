FROM ghcr.io/astral-sh/uv:0.11.19 AS uv
FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --no-python-downloads \
    && groupadd --gid 1000 scheduler \
    && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin scheduler
# Permissões fixas: um checkout feito com umask 077 não pode tornar o código ilegível.
COPY --chmod=0644 main.py google_api.py ./
COPY --chmod=0755 static/ static/
USER 1000:1000
EXPOSE 8082
CMD ["sh", "-c", "umask 077 && exec uvicorn main:app --host 0.0.0.0 --port 8082 --workers 1 --no-proxy-headers --no-access-log"]
