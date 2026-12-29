# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

FROM --platform=$BUILDPLATFORM node:22-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM --platform=$BUILDPLATFORM python:3.13-slim AS wheel
WORKDIR /src
RUN pip install --no-cache-dir build
COPY pyproject.toml hatch_build.py README.md LICENSE ./
COPY applire/ applire/
COPY --from=web /src/applire/static applire/static
RUN python -m build --wheel --outdir /dist

FROM python:3.13-slim
COPY --from=wheel /dist /dist
RUN pip install --no-cache-dir /dist/*.whl && rm -r /dist \
    && useradd --system --uid 10001 applire && install -d -o applire /data
USER applire
ENV APPLIRE_DATA=/data APPLIRE_HOST=0.0.0.0 PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8484
HEALTHCHECK --interval=30s --timeout=4s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8484/api/state', timeout=3)"]
CMD ["applire", "--no-browser"]
