# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Installs the app, uses it as a person would and stops at the first thing that is not right:

    python desktop/try_it.py <.dmg, setup.exe or, on Linux, the program> <folder for screenshots>

Only for a computer nobody uses, such as a CI runner. Nothing here talks to a model.
"""

from __future__ import annotations

import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from applire.config import default_data_dir

PACKAGE = Path(sys.argv[1]).absolute()
PICTURES = Path(sys.argv[2]).absolute()
URL = "http://localhost:8484"
MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
if MAC:
    APP = Path("/Applications/Applire.app")
    PROGRAM = APP / "Contents/MacOS/Applire"
elif WINDOWS:
    APP = PROGRAM = Path(os.environ["LOCALAPPDATA"], "Programs/Applire/Applire.exe")
else:
    APP = PROGRAM = PACKAGE


def install() -> None:
    if MAC:
        disk = Path(tempfile.mkdtemp())
        subprocess.run(
            ["hdiutil", "attach", "-nobrowse", "-quiet", "-mountpoint", disk, PACKAGE], check=True
        )
        subprocess.run(["rm", "-rf", APP], check=True)
        subprocess.run(["ditto", disk / APP.name, APP], check=True)
        subprocess.run(["hdiutil", "detach", "-quiet", "-force", disk], check=True)
    elif WINDOWS:
        subprocess.run([PACKAGE, "/VERYSILENT", "/SUPPRESSMSGBOXES"], check=True, timeout=120)


def remove() -> None:
    if MAC:
        subprocess.run(["rm", "-rf", APP], check=True)
    elif WINDOWS:
        subprocess.run([APP.parent / "unins000.exe", "/VERYSILENT"], check=True, timeout=120)


def double_click() -> None:
    if MAC:
        subprocess.run(["open", str(APP)], check=True)
    elif WINDOWS:
        os.startfile(APP)  # type: ignore[attr-defined]
    else:
        subprocess.Popen([str(APP)])


def ask(path: str, body: Any = None, method: str = "") -> bytes:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(URL + path, data, {"Content-Type": "application/json"})
    request.method = method or ("GET" if body is None else "POST")
    with urllib.request.urlopen(request, timeout=20) as answer:
        return answer.read()


def running() -> list[str]:
    """The Applire processes on this computer."""
    if WINDOWS:
        command = ["tasklist", "/fo", "csv", "/nh", "/fi", "imagename eq Applire.exe"]
        said = subprocess.run(command, capture_output=True, text=True).stdout
        # The number only. The line also has the memory in use, which never stays the same.
        return [line.split('","')[1] for line in said.splitlines() if "Applire.exe" in line]
    said = subprocess.run(["pgrep", "-f", str(PROGRAM)], capture_output=True, text=True).stdout
    return [pid for pid in said.split() if int(pid) != os.getpid()]


def until(what: str, check: Any, seconds: float = 60) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if found := check():
                print(f"  {what}", flush=True)
                return found
        except OSError:
            pass
        time.sleep(0.3)
    picture("failed")
    sys.exit(f"NOT: {what}. Running: {running()}")


def picture(name: str) -> None:
    PICTURES.mkdir(parents=True, exist_ok=True)
    try:
        if MAC:
            subprocess.run(["screencapture", "-x", str(PICTURES / f"{name}.png")], timeout=20)
        elif WINDOWS:
            from PIL import ImageGrab

            ImageGrab.grab().save(PICTURES / f"{name}.png")
    except (OSError, subprocess.SubprocessError) as error:
        print(f"  no picture: {error}")


def browser(close: bool = False) -> bool:
    """Whether a browser is open. Closing it shows whether the next double click opens one."""
    if not (MAC or WINDOWS):
        return True
    names = ["Safari", "Google Chrome", "firefox"] if MAC else ["msedge", "chrome", "firefox"]
    for name in names:
        if close and MAC:
            subprocess.run(["pkill", "-x", name], capture_output=True)
        elif close:
            subprocess.run(["taskkill", "/f", "/t", "/im", f"{name}.exe"], capture_output=True)
        elif MAC and subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0:
            return True
        elif WINDOWS:
            command = ["tasklist", "/nh", "/fi", f"imagename eq {name}.exe"]
            if name in subprocess.run(command, capture_output=True, text=True).stdout:
                return True
    return False


def message(name: str) -> None:
    """There is a message on the screen. Take a picture and close it."""
    if MAC:
        see, close = ["pgrep", "-lx", "osascript"], ["pkill", "-x", "osascript"]
    elif WINDOWS:
        see = ["tasklist", "/nh", "/fi", "windowtitle eq Applire"]
        close = ["taskkill", "/f", "/im", "Applire.exe"]
    else:
        return time.sleep(3)

    def shown() -> bool:
        said = subprocess.run(see, capture_output=True, text=True).stdout
        return "osascript" in said or "Applire.exe" in said

    until("a message is shown", shown)
    time.sleep(2)
    picture(name)
    subprocess.run(close, capture_output=True)


def a_pdf_from_the_example() -> str:
    ask("/api/settings", {"ui": "de"}, "PUT")
    demo = json.loads(ask("/api/demo", {}))
    for ending, start in (("pdf", b"%PDF"), ("docx", b"PK")):
        content = ask(f"/api/applications/{demo['application']}/download/cv.{ending}")
        assert content.startswith(start), content[:80]
        if ending == "pdf":
            (PICTURES / "example.pdf").write_bytes(content)
            text = PdfReader(io.BytesIO(content)).pages[0].extract_text()
            name = json.loads(ask(f"/api/people/{demo['person']}"))["name"]
            assert name in text, text[:300]
    return demo["person"]


def main() -> None:
    PICTURES.mkdir(parents=True, exist_ok=True)
    database = default_data_dir() / "applire.db"
    assert not database.exists(), f"{database} is somebody's. This needs an empty computer."
    assert not running()

    print("Installing")
    install()
    assert PROGRAM.exists()

    print("The first double click")
    browser(close=True)
    begin = time.monotonic()
    double_click()
    until("Applire answers", lambda: ask("/api/state"), 120)
    print(f"  after {time.monotonic() - begin:.1f} seconds")
    until("a browser opens", browser)
    until("one process stays", lambda: len(running()) == 1)
    until("the data is where the command line has it", database.exists)
    time.sleep(6)
    picture("1-started")

    print("The example")
    person = a_pdf_from_the_example()
    print("  has a PDF and a Word file")

    print("An agent that starts programs")
    made = json.loads(ask(f"/api/people/{person}/agents", {"name": "Test"}))
    assert Path(made["program"]) == PROGRAM or not (MAC or WINDOWS), made["program"]
    before = running()
    browser(close=True)
    hello = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    agent = subprocess.Popen(
        [made["program"], "mcp"], env=os.environ | {"APPLIRE_KEY": made["key"]},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    assert agent.stdin and agent.stdout
    guard = threading.Timer(60, agent.kill)  # or it would wait for an answer forever
    guard.start()
    asked = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello}
    agent.stdin.write(json.dumps(asked).encode() + b"\n")
    agent.stdin.flush()
    said = agent.stdout.readline()
    assert b'"serverInfo"' in said, said
    guard.cancel()
    agent.kill()
    agent.wait()
    until("and starts nothing else", lambda: running() == before)
    assert not (MAC or WINDOWS) or not browser(), "it opened a browser"
    print("  gets an answer")

    print("The second double click")
    first = running()
    print(f"  so far there is {first}")
    browser(close=True)
    until("the browser is closed", lambda: not (MAC or WINDOWS) or not browser())
    double_click()
    until("a browser opens", browser)
    until("it is still the same process", lambda: running() == first)

    print("Quitting")
    ask("/api/quit", {})
    until("no process is left", lambda: not running(), 15)

    print("Another program on the port")
    taken = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 8484), http.server.SimpleHTTPRequestHandler
    )
    threading.Thread(target=taken.serve_forever, daemon=True).start()
    double_click()
    message("2-port-taken")
    until("and nothing else runs", lambda: not running(), 15)
    taken.shutdown()
    taken.server_close()

    print("A broken database")
    whole = database.read_bytes()
    rest = [database.with_name(database.name + end) for end in ("-wal", "-shm")]
    assert not any(f.exists() for f in rest), "it was not closed properly"
    database.write_bytes(b"This is not a database. " * 50)
    double_click()
    message("3-broken-database")
    until("and nothing else runs", lambda: not running(), 15)
    database.write_bytes(whole)

    print("Starting again")
    double_click()
    until("the example is still there", lambda: ask(f"/api/people/{person}"))
    until("a browser opens", browser)
    if not (MAC or WINDOWS):
        time.sleep(1)  # no browser to wait for here, and the double click may still be looking
        ask("/api/quit", {})
        return

    print("An update while it is running")
    install()
    double_click()
    until("the example is still there", lambda: ask(f"/api/people/{person}"))

    print("Deleting the app")
    if MAC:
        ask("/api/quit", {})
    remove()
    until("the app is gone", lambda: not APP.exists() and not running())
    assert database.stat().st_size > 10_000
    print("  and the data is still there")


if __name__ == "__main__":
    os.chdir(tempfile.mkdtemp())  # what we serve on the port must not be this repository
    main()
