# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The backend image runs an init process as PID 1 (GB-2a).

uvicorn does not reap the Chromium processes that exit under it, so every PDF
render left ``<defunct>`` entries until the container restarted. The init is the
IMAGE's ENTRYPOINT (not a compose ``init: true``): ``docker run`` and every image
built ``FROM`` this one inherit it, and a compose file that sets only ``command:``
(the retention worker, the MCP server, the dev ``--reload`` line) keeps it.

Pinned here: the ENTRYPOINT is tini in subreaper mode, forwards the stop signal to
uvicorn only (no ``-g``: uvicorn's own ``--timeout-graceful-shutdown`` stays the
stop path, see ``test_compose_stop_grace.py``), the image installs it, and no
compose file bypasses it with its own ``entrypoint:`` for a service that runs the
backend image.
"""

import json
import re
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DOCKERFILE = (_REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
_BACKEND_IMAGE = re.compile(r"applire-backend|applire-backend:ci-auth")


def _entrypoint() -> list[str]:
    lines = [ln for ln in _DOCKERFILE.splitlines() if ln.startswith("ENTRYPOINT ")]
    assert len(lines) == 1, "backend/Dockerfile: exactly one ENTRYPOINT"
    return json.loads(lines[0][len("ENTRYPOINT "):])


def test_the_entrypoint_is_tini_in_subreaper_mode():
    argv = _entrypoint()
    assert argv[0].endswith("/tini")
    assert "-s" in argv and argv[-1] == "--"


def test_a_clean_stop_keeps_exit_status_zero():
    # uvicorn re-raises SIGTERM after its graceful shutdown once it is not PID 1;
    # without `-e 143` the container would report exit 143 for a clean stop
    argv = _entrypoint()
    assert argv[argv.index("-e") + 1] == "143"


def test_the_stop_signal_goes_to_uvicorn_only():
    # -g would also SIGTERM the render's Chromium, cutting short the graceful stop
    assert "-g" not in _entrypoint()


def test_the_image_installs_tini():
    assert re.search(r"apt-get install[^\n]*\btini\b", _DOCKERFILE.replace("\\\n", " "))


def test_the_command_stays_a_cmd_so_a_compose_command_keeps_the_init():
    assert any(ln.startswith("CMD ") for ln in _DOCKERFILE.splitlines())


def _loader():
    class L(yaml.SafeLoader):
        pass

    L.add_multi_constructor("!", lambda loader, _s, node: loader.construct_scalar(node)
                            if isinstance(node, yaml.ScalarNode)
                            else loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode)
                            else loader.construct_mapping(node))
    return L


def test_no_compose_service_on_the_backend_image_replaces_the_entrypoint():
    seen = 0
    for path in sorted(_REPO_ROOT.glob("docker-compose*.yml")):
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_loader())  # noqa: S506 — SafeLoader subclass
        for name, svc in (data.get("services") or {}).items():
            uses_backend_image = _BACKEND_IMAGE.search(str(svc.get("image", ""))) or name == "backend"
            if uses_backend_image:
                seen += 1
                assert "entrypoint" not in svc, f"{path.name}: {name} bypasses the image's init"
    assert seen >= 4  # backend, retention, mcp in the shipped file, and the overlays
