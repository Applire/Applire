# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# What goes into the app. Build the web interface and collect the licences first:
#   uv run --group desktop python desktop/licences.py build/licences
#   uv run --group desktop pyinstaller --noconfirm desktop/applire.spec
import platform
import sys
from pathlib import Path

from PIL import Image
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

from applire import __version__

ROOT = Path(SPECPATH).parent
if not (ROOT / "applire/static/index.html").exists():
    raise SystemExit("Build the web interface first: cd web && npm ci && npm run build")
if not (ROOT / "build/licences/README.txt").exists():
    raise SystemExit("Collect the licences first: python desktop/licences.py build/licences")

NUMBER = __version__.split("-")[0]
ICON = str(ROOT / "web/public/icons/icon-512.png")

if sys.platform == "win32":
    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    Image.open(ICON).save(ICON := str(ROOT / "build/applire.ico"), sizes=sizes)

datas = collect_data_files("applire") + [(str(ROOT / "build/licences"), "licences")]
binaries = []
hidden = collect_submodules("applire") + collect_submodules("uvicorn")
for package in ("typst", "pypdfium2", "pypdfium2_raw", "docx"):
    more_datas, more_binaries, more_hidden = collect_all(package)
    datas += more_datas
    binaries += more_binaries
    hidden += more_hidden
datas += copy_metadata("mcp")

analysis = Analysis(
    [str(ROOT / "desktop/start.py")],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "PyInstaller", "setuptools"],
)
program = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="Applire",
    icon=ICON,
    console=False,
)
folder = COLLECT(program, analysis.binaries, analysis.datas, name="Applire")
if sys.platform == "darwin":
    # An Apple developer certificate would go into EXE above: codesign_identity and entitlements_file.
    BUNDLE(
        folder,
        name="Applire.app",
        icon=ICON,
        bundle_identifier="de.applire.app",
        info_plist={
            "CFBundleShortVersionString": NUMBER,
            "CFBundleVersion": NUMBER,
            # The workflow checks this against what the libraries inside ask for.
            "LSMinimumSystemVersion": "13.0" if platform.machine() == "arm64" else "15.0",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHumanReadableCopyright": "© 2026 Tobias Rosenbaum, AGPL-3.0",
        },
    )
