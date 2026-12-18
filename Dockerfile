FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS base
WORKDIR /app

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock .python-version README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM base AS runtime
ENV PATH="/app/.venv/bin:${PATH}" HOME=/home/castlestudio \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ARG CASTLESTUDIO_UID=1000
ARG CASTLESTUDIO_GID=1000
# Docker copies the private history directory into a new volume on first use.
RUN mkdir -p "$HOME/.config/castlestudio" && chown -R "$CASTLESTUDIO_UID:$CASTLESTUDIO_GID" "$HOME" \
    && install -d -m 0700 -o "$CASTLESTUDIO_UID" -g "$CASTLESTUDIO_GID" /var/lib/castlestudio/history
COPY --from=build /app/.venv /app/.venv
USER ${CASTLESTUDIO_UID}:${CASTLESTUDIO_GID}
EXPOSE 8765
ENTRYPOINT ["castlestudio"]
CMD ["--help"]
