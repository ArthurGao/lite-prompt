# lite-prompt in served mode (design §17.4): the viewer's page built with Node, the Python app
# with git, run as a non-root user. Build from the repository root (the compose file does):
#   docker compose -f deploy/compose.yaml build
# Native on linux/arm64 (Oracle A1) and linux/amd64. No secret is ever an ARG, ENV or file here:
# the proxy secret and the GitHub token come from the host's .env at run time.

ARG PYTHON_IMAGE=python:3.12.16-slim-trixie

# --- 1. The viewer's page (frontend/dist) ---
FROM node:22.23.4-slim AS frontend
ENV CI=1 COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
WORKDIR /src/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# --- 2. The Python app with the page inside, in a virtualenv ---
FROM ghcr.io/astral-sh/uv:0.10.8 AS uv

FROM ${PYTHON_IMAGE} AS backend
COPY --from=uv /uv /usr/local/bin/uv
# --frozen, not --locked: the lock is checked by `uv sync --locked` in development and CI
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /src/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY backend/README.md ./
COPY backend/src/ src/
COPY --from=frontend /src/frontend/dist/ src/lite_prompt/server/static/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable \
    && /opt/venv/bin/python -c "import lite_prompt.server.run as r; assert (r.STATIC_DIR / 'index.html').is_file()"
# The token estimate's encoding (design §11), fetched once here: tiktoken downloads it on first use
# with no timeout, which a served container must never wait on.
RUN TIKTOKEN_CACHE_DIR=/opt/tiktoken /opt/venv/bin/python -c \
    "import tiktoken; assert tiktoken.get_encoding('o200k_base').encode_ordinary('hello world') == [24912, 2375]"

# --- 3. Runtime: python + git + the virtualenv ---
# git pulls in perl (~50 MB) for porcelain lite-prompt never runs (send-email, svn, add -i); the
# plumbing it uses (clone, fetch, remote, rev-parse, ls-tree, cat-file, log, diff) is C. Removing
# it keeps the image under 300 MB (design §15 P5); perl-base, an essential package, stays.
FROM ${PYTHON_IMAGE}
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && dpkg --purge --force-depends $(dpkg-query -W -f '${Package}\n' \
        perl 'perl-modules-*' 'libperl*' liberror-perl git-man) \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc/* \
    && groupadd --gid 10001 liteprompt \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /data \
        --shell /usr/sbin/nologin liteprompt \
    && mkdir -p /data /etc/lite-prompt \
    && chown 10001:10001 /data
COPY --from=backend /opt/venv /opt/venv
COPY --from=backend /opt/tiktoken /opt/tiktoken
# HOME on the tmpfs: git reads (and never needs to write) a global config there.
# /data: the cache clones (a named volume); the root filesystem is mounted read-only.
ENV PATH=/opt/venv/bin:$PATH \
    HOME=/tmp \
    LITE_PROMPT_CACHE_DIR=/data \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001:10001
WORKDIR /data
EXPOSE 8780
# The container's own probe: loopback, no Origin, no proxy secret (the guard's one exception).
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8780/api/health', timeout=4)"]
CMD ["liteprompt", "serve", "--config", "/etc/lite-prompt/lite-prompt.toml"]
