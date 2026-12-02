# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""
Entry point: python -m applire.mcp

Starts the Applire MCP server on stdio. The remote door (Streamable HTTP at
``/mcp``, ADR-106) is not this process: the backend serves it when the operator
sets ``MCP_HTTP_ENABLED=true``.

Usage:
    cd backend
    APPLIRE_AGENT_TOKEN=apl_… python -m applire.mcp

Without a valid agent token (Settings → Tokens in Applire) the process prints a
message to stderr and exits 1 (ADR-091 cl. 17, S-5).
"""
import asyncio
import os
import sys


async def _startup() -> None:
    """Fences, instance secret, agent identity — all before ``mcp.run`` (ADR-091 cl. 3, 17, 18).

    Runs in its own event loop; the pooled connections it opened are disposed of
    at the end so ``mcp.run``'s loop starts clean.
    """
    from applire.auth import harness
    from applire.auth.links import load_instance_secret
    from applire.config import settings
    from applire.db.session import engine
    from applire.mcp import identity
    from applire.mcp.deps import get_db

    try:
        async with get_db() as db:
            # ADR-091 cl. 3: the harness fences hold for this process too —
            # except the profile-count boot latch (MD-26: the stdio door is
            # reachable only with host access; fence (b) is re-checked per call).
            await harness.enforce_at_startup(db, door="stdio")
            # ADR-091 cl. 18: signed document links need the instance secret.
            await load_instance_secret(db)
            await identity.establish(db, settings.applire_agent_token)
    finally:
        await engine.dispose()


def _install_stderr_logging() -> None:
    """One stderr handler on the root logger, with the secret-redaction filter.

    stdout is the protocol channel, so every record goes to stderr. Installed
    before anything logs: FastMCP's own ``logging.basicConfig`` (run when the
    server module is imported) is then a no-op, and every record of this
    process — ``applire.*``, ``mcp.*`` and an exception escaping a tool —
    passes the same scrub ``main.py`` installs for the HTTP process.
    """
    import logging

    from applire.config import settings
    from applire.redaction import install_secret_redaction

    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s [%(name)s] %(message)s"))
        root.addHandler(handler)
        root.setLevel(settings.log_level.upper())
    install_secret_redaction(*root.handlers)
    # ADR-106 cl. 9: the SDK's DEBUG lines carry tool arguments (vault content).
    logging.getLogger("mcp").setLevel(logging.WARNING)
    # One switch (ADR-087 cl. 9 amended 2026-11-18): at LOG_LEVEL=DEBUG content
    # lines go to their own file, never to stderr.
    from applire.content_log import configure_content_logging

    configure_content_logging(*root.handlers)


def main() -> None:
    _install_stderr_logging()
    transport = os.environ.get("MCP_TRANSPORT", "stdio").lower()
    if transport != "stdio":
        print(
            f"ERROR: MCP_TRANSPORT={transport!r} is not supported by `python -m applire.mcp`; "
            "it speaks stdio only. For remote clients, set MCP_HTTP_ENABLED=true on the "
            "backend and connect to <APPLIRE_BASE_URL>/mcp (ADR-106).",
            file=sys.stderr,
        )
        sys.exit(1)

    from applire.auth.harness import HarnessRefused, log_refusal
    from applire.mcp.identity import AgentStartRefused

    try:
        asyncio.run(_startup())
    except AgentStartRefused as exc:
        # S-5: no valid agent token → refuse to start (stdout is the protocol channel).
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except HarnessRefused as exc:
        log_refusal(exc)
        print(f"Applire MCP: AUTH_HARNESS refused: {exc.reason}", file=sys.stderr)
        sys.exit(1)

    from applire.mcp.server import mcp, warn_if_base_url_unset

    warn_if_base_url_unset()
    # The SDK's stdio transport, with an unreadable line answered (mcp/stdio.py).
    import anyio

    from applire.mcp.stdio import serve

    anyio.run(serve, mcp)


if __name__ == "__main__":
    main()
