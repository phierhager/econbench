# PyInstaller specification for the EconBench desktop programs.
# Build through packaging/desktop/build.py, which supplies the environment.
# ruff: noqa  (PyInstaller injects Analysis, PYZ, EXE, COLLECT, BUNDLE, SPECPATH)

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

from econbench import __version__
from econbench.engine import SCIENTIFIC_MODULES

ICONS = Path(os.environ["ECONBENCH_ICON_DIR"])
NAME = "EconBench"

# Modules imported by name at runtime, which static analysis cannot see.
hidden = collect_submodules("uvicorn") + collect_submodules("econbench")
if sys.platform.startswith("linux"):
    hidden += [
        "webview.platforms.qt",
        "qtpy",
        "PyQt6.QtWebEngineWidgets",
        "PyQt6.QtWebEngineCore",
        "PyQt6.QtWebChannel",
        "PyQt6.QtNetwork",
    ]
elif sys.platform == "win32":
    hidden += ["webview.platforms.winforms", "webview.platforms.edgechromium", "clr"]
elif sys.platform == "darwin":
    hidden += ["webview.platforms.cocoa"]

analysis = Analysis(
    [str(Path(SPECPATH) / "launch.py")],
    # Scientific sources are also data: results fingerprint their exact bytes.
    datas=collect_data_files(
        "econbench", include_py_files=True, includes=["static/**/*", *SCIENTIFIC_MODULES]
    ),
    hiddenimports=hidden,
    # Test and unused GUI toolkits only add size and attack surface.
    excludes=["tkinter", "pytest", "PIL", "PyQt5", "PySide2", "PySide6", "gi", "cefpython3"],
    noarchive=False,
)

# Qt WebEngine (Widgets) links Qt Quick/QML core but none of these optional
# Qt modules; dropping them roughly halves the Linux download.
UNUSED_QT = (
    "Qt6Quick3D",
    "Qt6QuickControls2",
    "Qt6QuickDialogs2",
    "Qt6QuickTemplates2",
    "Qt6QuickParticles",
    "Qt6QuickShapes",
    "Qt6Multimedia",
    "Qt6ShaderTools",
    "Qt6Pdf",
    "Qt6VirtualKeyboard",
    "PyQt6/Qt6/qml/",
)


def needed(entry):
    destination = entry[0].replace("\\", "/")
    return not any(name in destination for name in UNUSED_QT)


analysis.binaries = [entry for entry in analysis.binaries if needed(entry)]
analysis.datas = [entry for entry in analysis.datas if needed(entry)]
pyz = PYZ(analysis.pure)
icon = str(ICONS / ("econbench.ico" if sys.platform == "win32" else "econbench.icns"))
executable = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    icon=None if sys.platform.startswith("linux") else icon,
    upx=False,
    codesign_identity=os.environ.get("ECONBENCH_CODESIGN_IDENTITY") or None,
    entitlements_file=None,
)
collected = COLLECT(executable, analysis.binaries, analysis.datas, name=NAME, upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        collected,
        name=f"{NAME}.app",
        icon=icon,
        bundle_identifier="org.econbench.desktop",
        version=__version__,
        info_plist={
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": __version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            # Permit only the program's own loopback server over plain HTTP.
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        },
    )
