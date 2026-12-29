# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Applire as an app: a double click instead of a terminal.

Every double click runs this once. It looks for a running Applire, starts one if there is none,
opens the browser and is gone again. The server is a process of its own, so a second double click
is the same as the first and leads back to the page. Quitting happens on that page.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from typing import Any

import httpx2

from . import __version__
from .config import Config

PATIENCE = 120  # seconds; the very first start is slow while the system looks through the files
WORDS = {
    "de": {
        "taken": "Ein anderes Programm belegt den Anschluss {port}, vielleicht ein zweites "
        "Applire. Beende es und öffne Applire dann noch einmal.",
        "failed": "Applire konnte nicht starten:\n\n{reason}\n\nDeine Daten liegen in {folder}",
        "slow": "Es hat nach zwei Minuten noch nicht geantwortet.",
    },
    "en": {
        "taken": "Another program is using port {port}, perhaps a second Applire. "
        "Quit it, then open Applire again.",
        "failed": "Applire could not start:\n\n{reason}\n\nYour data is in {folder}",
        "slow": "It has not answered after two minutes.",
    },
}


def main() -> None:
    # A program without a window has nowhere to print to, and some libraries do not expect that.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    port = int(os.environ.get("APPLIRE_PORT") or 8484)
    match sys.argv[1:]:
        case []:
            sys.exit(open_app(Config.from_env(), port))
        case ["serve"]:
            serve(Config.from_env(), port)
        case ["quit"]:
            if is_ours(who_answers(port), Config.from_env()):
                ask_to_quit(port)
        case _:  # everything the command line can do, for agents and for finding faults
            from .cli import main as command_line

            command_line()


# --- The double click ------------------------------------------------------------------------------


def open_app(config: Config, port: int) -> int:
    words = WORDS[system_language()]
    there = who_answers(port)
    if there is not None and not is_ours(there, config):
        tell(words["taken"].format(port=port))
        return 1
    if there and there.get("app") and there["version"] != __version__ and ask_to_quit(port):
        there = None  # the app was replaced by another version while the old one was running
    if there is None and (reason := start(config, port, words["slow"])):
        tell(words["failed"].format(reason=reason, folder=config.data_dir))
        return 1
    show(f"http://localhost:{port}")
    return 0


def who_answers(port: int) -> dict[str, Any] | None:
    """The state of the Applire on this port, {} if it is something else, None if nobody is there."""
    try:
        # Windows takes seconds to say that nobody listens. A listener on this computer is instant.
        patience = httpx2.Timeout(5, connect=0.5)
        with httpx2.Client(trust_env=False, timeout=patience) as client:
            state = client.get(f"http://localhost:{port}/api/state").json()
    except (httpx2.ConnectError, httpx2.ConnectTimeout):
        return None
    except (httpx2.HTTPError, ValueError):
        return {}
    return state if isinstance(state, dict) and "version" in state else {}


def is_ours(there: dict[str, Any] | None, config: Config) -> bool:
    """An Applire in Docker answers here as well, but it has other people's data, or none."""
    if not there:
        return False
    if config.password:  # then it does not tell strangers more than that
        return bool(there.get("password"))
    return there.get("home") == str(config.data_dir.absolute())


def start(config: Config, port: int, too_slow: str) -> str:
    """Start the server as a process that outlives this one. Returns what went wrong, or nothing."""
    myself = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", __name__]
    away: dict[str, Any] = (
        {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        if sys.platform == "win32"
        else {"start_new_session": True}
    )
    server = subprocess.Popen(
        [*myself, "serve"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        cwd=Path.home(),  # and not in the app's own folder, which could then not be deleted
        env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"},
        **away,
    )  # fmt: skip
    end = time.monotonic() + PATIENCE
    while time.monotonic() < end:
        if server.poll() is not None:
            # Two double clicks at once: the other one was faster, and that is fine.
            if is_ours(who_answers(port), config):
                return ""
            said = server.stderr.read().decode(errors="replace") if server.stderr else ""
            return (said.strip().splitlines() or [f"Code {server.returncode}"])[-1]
        if is_ours(who_answers(port), config):
            return ""
        time.sleep(0.2)
    server.kill()
    return too_slow


def ask_to_quit(port: int) -> bool:
    try:
        with httpx2.Client(trust_env=False, timeout=5) as client:
            client.post(f"http://localhost:{port}/api/quit").raise_for_status()
    except httpx2.HTTPError:
        return False
    for _ in range(50):
        if who_answers(port) is None:
            return True
        time.sleep(0.2)
    return False


# --- The server --------------------------------------------------------------------------------------


def serve(config: Config, port: int) -> None:
    try:
        import uvicorn

        from .api import create_app

        class Server(uvicorn.Server):
            async def startup(self, *args: Any, **more: Any) -> None:
                await super().startup(*args, **more)
                if self.started:
                    fall_silent()

        def leave() -> None:
            server.should_exit = True
            # Not even work under way may keep it alive. That is offered again at the next start.
            timer = threading.Timer(5, os._exit, [0])
            timer.daemon = True
            timer.start()

        server = Server(
            uvicorn.Config(
                create_app(config, leave=leave), host="127.0.0.1", port=port,
                log_level="warning", proxy_headers=False, timeout_graceful_shutdown=2,
            )
        )  # fmt: skip
        server.run()
    except Exception:
        traceback.print_exc()
        sys.exit(1)


def fall_silent() -> None:
    """Until here, whoever started us was listening. From now on nobody is, and a log file is no
    alternative: errors can quote what somebody wrote about themselves."""
    with open(os.devnull, "w") as nowhere:
        os.dup2(nowhere.fileno(), sys.stderr.fileno())


# --- What the system has to do ------------------------------------------------------------------------


def show(url: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", url], check=False)
    else:
        webbrowser.open(url)


def tell(text: str) -> None:
    if sys.platform == "darwin":
        script = 'on run argv\ndisplay alert "Applire" message (item 1 of argv)\nend run'
        subprocess.run(["/usr/bin/osascript", "-e", script, text], check=False)
    elif sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "Applire", 0x40 | 0x10000)
    else:
        print(text, file=sys.stderr)


def system_language() -> str:
    """What is said before the browser is open cannot follow the setting in Applire."""
    if sys.platform == "win32":
        import ctypes

        return "de" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 7 else "en"
    if sys.platform == "darwin":
        asked = ["/usr/bin/defaults", "read", "-g", "AppleLanguages"]
        first = subprocess.run(asked, capture_output=True, text=True, check=False).stdout
        return "de" if first.strip(' (\n"').startswith("de") else "en"
    return "de" if os.environ.get("LANG", "").startswith("de") else "en"


if __name__ == "__main__":
    main()
