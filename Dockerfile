FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --locked --no-dev
COPY dashboard ./dashboard
ENV PATH="/app/.venv/bin:$PATH"
CMD ["uvicorn", "hawkeye.app:app", "--host", "0.0.0.0", "--port", "8765"]
