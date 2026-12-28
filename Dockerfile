FROM scratch AS model
ARG BGE=https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a
ADD --chmod=644 --checksum=sha256:828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35 \
    ${BGE}/onnx/model.onnx /model/model.onnx
ADD --chmod=644 --checksum=sha256:d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66 \
    ${BGE}/tokenizer.json /model/tokenizer.json

FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /usr/local/bin/uv
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable

FROM build AS tests
ENV PYDANTIC_AI_NO_BANNER=1 PYDANTIC_AI_NO_VERSION_CHECK=1
RUN uv sync --locked --no-editable
COPY --from=model /model /app/model
COPY alembic.ini ./
COPY alembic/ alembic/
COPY tests/ tests/
CMD ["/app/.venv/bin/pytest", "-q"]

FROM python:3.14-slim AS runtime
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYDANTIC_AI_NO_BANNER=1 \
    PYDANTIC_AI_NO_VERSION_CHECK=1
COPY --from=model /model /app/model
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic/ alembic/
USER 10001:10001
CMD ["uvicorn", "wealth_api.main:app", "--no-access-log", "--host", "0.0.0.0", "--port", "8000"]
