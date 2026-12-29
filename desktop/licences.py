# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Collects the licences of everything that ships inside the app: python desktop/licences.py <folder>

Whoever passes a library on has to pass its licence on. A library without one stops the build.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import sysconfig
from importlib.metadata import Distribution, distribution
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).parent.parent
TEXT = re.compile(r"(licen[sc]e|copying|copyright|notice|authors)", re.IGNORECASE)


def shipped(name: str, extras: frozenset[str], found: dict[str, Distribution]) -> None:
    """The library and everything it needs on this system, all the way down."""
    dist = distribution(name)
    key = re.sub(r"[-_.]+", "-", dist.name).lower()
    if key in found and not extras:
        return
    found[key] = dist
    for line in dist.requires or []:
        need = Requirement(line)
        if not need.marker or any(need.marker.evaluate({"extra": e}) for e in extras or {""}):
            shipped(need.name, frozenset(need.extras), found)


def python_libraries(target: Path) -> list[str]:
    found: dict[str, Distribution] = {}
    shipped("applire", frozenset(), found)
    del found["applire"]
    shipped("pyinstaller", frozenset(), only := {})  # only its starter is in the app, not its tools
    found["pyinstaller"] = only["pyinstaller"]
    lines = []
    for name, dist in sorted(found.items()):
        folder = target / f"{name}-{dist.version}"
        for file in dist.files or []:
            path = Path(str(file))
            inside = any(part.endswith(".dist-info") for part in path.parts)
            if inside and (TEXT.search(path.name) or {"licenses", "sboms"} & set(path.parts)):
                folder.mkdir(parents=True, exist_ok=True)
                source = Path(str(dist.locate_file(file)))
                copy = folder / path.name
                if copy.exists() and copy.read_bytes() != source.read_bytes():
                    copy = folder / "-".join(path.parts[-2:])
                shutil.copyfile(source, copy)
        named = dist.metadata.get("License-Expression") or next(
            (c.split(" :: ")[-1] for c in dist.metadata.get_all("Classifier") or [] if "License ::" in c),
            dist.metadata.get("License", "").split("\n")[0],
        )  # fmt: skip
        if not folder.exists() and not named:
            sys.exit(f"{name} says nothing about its licence")
        if not folder.exists():
            print(f"{name}: no licence text in the package, only its name: {named}")
        lines.append(f"{name} {dist.version}: {named or 'see folder'}")
    return lines


def web_libraries(target: Path) -> list[str]:
    lock = json.loads((ROOT / "web/package-lock.json").read_text("utf-8"))
    lines = []
    for where, package in sorted(lock["packages"].items()):
        source = ROOT / "web" / where
        if not where or package.get("dev") or not source.exists():
            continue
        name = where.split("node_modules/")[-1]
        texts = [f for f in source.iterdir() if f.is_file() and TEXT.search(f.name)]
        folder = target / f"{name.replace('/', '-').strip('@')}-{package['version']}"
        for file in texts:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, folder / file.name)
        if not texts:
            print(
                f"{name}: no licence text in the package, only its name: {package.get('license')}"
            )
        lines.append(f"{name} {package['version']}: {package['license']}")
    return lines


def main(target: Path) -> None:
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    shutil.copyfile(ROOT / "LICENSE", target / "Applire.txt")
    stdlib = Path(sysconfig.get_path("stdlib"))
    python = next(p for p in (stdlib / "LICENSE.txt", stdlib.parent / "LICENSE.txt") if p.exists())
    shutil.copyfile(python, target / "Python.txt")
    # Compiled into Python, whose own licence file does not mention them.
    shutil.copytree(ROOT / "desktop/c-libraries", target / "c-libraries")
    lines = python_libraries(target / "python") + web_libraries(target / "web")
    (target / "README.txt").write_text(
        "Applire is free software under the AGPL-3.0 (Applire.txt).\n"
        "Its source code: https://github.com/Applire/Applire\n\n"
        "It contains Python (Python.txt, c-libraries), typefaces under the SIL Open Font License\n"
        "(applire/render/fonts) and these libraries, each with its own licence:\n\n"
        + "\n".join(lines)
        + "\n",
        "utf-8",
    )
    print(f"{len(lines)} libraries")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
