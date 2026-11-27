FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

# US371: the MCP Registry verifies that this image belongs to the server entry
# by reading this label; it must equal `name` in the repository's server.json
# (pinned by tests/unit/test_mcp_registry_listing.py).
LABEL io.modelcontextprotocol.server.name="io.github.Applire/applire"

# An init process is PID 1: uvicorn does not reap the Chromium processes that
# exit under it (every PDF render leaves `<defunct>` entries otherwise). It is the
# image's ENTRYPOINT, not a compose `init: true`, so `docker run` and any image
# built FROM this one inherit it; `-s` makes it reap orphans even where it is not
# PID 1 (a compose `init: true` on top). It forwards SIGTERM to uvicorn only
# (no `-g`): the graceful stop below is uvicorn's own; `-e 143` keeps a clean
# stop's exit status 0 (uvicorn re-raises SIGTERM once it is not PID 1)
# (tests/unit/test_compose_stop_grace.py, tests/unit/test_backend_image_init.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN pip install --no-cache-dir -e .

EXPOSE 8000

ENTRYPOINT ["/usr/bin/tini", "-s", "-e", "143", "--"]

# On a stop, running renders get 10 s, then they are cancelled and end failed
# (with the retry) and the usage drain runs; docker-compose.yml's
# stop_grace_period covers that (tests/unit/test_compose_stop_grace.py).
CMD ["uvicorn", "applire.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "10"]
