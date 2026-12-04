FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.2 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy GRIDLENS_DATA_DIR=/data GRIDLENS_HOST=0.0.0.0
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev && useradd --uid 10001 --create-home gridlens && mkdir /data && chown gridlens:gridlens /data
USER gridlens
EXPOSE 8000
CMD ["/app/.venv/bin/gridlens", "serve"]
