# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""`applire` starts everything: one process, one database file, one browser tab."""

from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import sys
import threading
import webbrowser

import uvicorn

from . import __version__
from .config import Config


def is_local(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def main() -> None:
    parser = argparse.ArgumentParser(prog="applire", description="Bewerbungen, die stimmen.")
    parser.add_argument("--host", default=os.environ.get("APPLIRE_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("APPLIRE_PORT", "8484")))
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    parser.add_argument("--version", action="version", version=f"Applire {__version__}")
    args = parser.parse_args()
    config = Config.from_env()

    if not is_local(args.host) and not config.password:
        sys.exit(
            "Applire is about to be reachable from other computers, and your career would be too.\n"
            "Set a password first, for example:\n\n"
            "    APPLIRE_PASSWORD='something long' applire --host 0.0.0.0\n"
        )
    if config.password and len(config.password) < 10:
        sys.exit("APPLIRE_PASSWORD should have at least 10 characters.")

    from .api import create_app

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    app = create_app(config)
    url = f"http://localhost:{args.port}"
    print(f"\n  Applire {__version__}\n  {url}\n  Data: {config.data_dir}\n")
    if is_local(args.host) and not args.no_browser and sys.stdout.isatty():
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    main()
