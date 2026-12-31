# -*- mode: python ; coding: utf-8 -*-
# PyInstaller-Spezifikation für tv2m4b.app (Apple Silicon / arm64).
# Aufruf über scripts/build_app.sh – nicht direkt nötig.
import re
from pathlib import Path

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "tv2m4b" / "__init__.py").read_text()).group(1)

binaries = []
for tool in ("ffmpeg", "ffprobe"):
    p = ROOT / "vendor" / "bin" / tool
    if not p.exists():
        raise SystemExit(f"{p} fehlt – bitte zuerst scripts/fetch_ffmpeg.sh ausführen")
    binaries.append((str(p), "bin"))

datas = [(str(ROOT / "resources"), "resources")]
# Benutzerhandbuch als PDF für „Hilfe → tv2m4b-Benutzerhandbuch“ (erzeugt von scripts/build_docs.py,
# das build_app.sh vor PyInstaller aufruft).
MANUAL = ROOT / "build" / "docs" / "Benutzerhandbuch.pdf"
if not MANUAL.exists():
    raise SystemExit(f"{MANUAL} fehlt – bitte zuerst: .venv/bin/python scripts/build_docs.py build/docs")
datas.append((str(MANUAL), "resources/docs"))
# providers/ steht unter der GPL-3.0 – der Lizenztext gehört in die App
datas.append((str(ROOT / "tv2m4b" / "providers" / "LICENSE"), "tv2m4b/providers"))

a = Analysis(
    [str(ROOT / "run_tv2m4b.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    # h2/hpack/hyperframe: HTTP/2 für DNS-over-HTTPS (httpx lädt sie erst zur Laufzeit)
    hiddenimports=["keyring.backends.macOS", "h2", "h2.connection", "hpack", "hyperframe"],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtMultimedia", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="tv2m4b",
    console=False,
    target_arch="arm64",
    codesign_identity=None,          # Ad-hoc-Signatur; Developer-ID-Signatur macht sign_and_notarize.sh
    entitlements_file=str(ROOT / "packaging" / "entitlements.plist"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="tv2m4b")
app = BUNDLE(
    coll,
    name="tv2m4b.app",
    icon=str(ROOT / "resources" / "tv2m4b.icns"),
    bundle_identifier="de.tv2m4b.app",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "tv2m4b",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "15.0",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.utilities",
        "NSHumanReadableCopyright": "Privates Werkzeug – Inhalte nur zum privaten Gebrauch",
        # Begründungen, die macOS beim ersten Zugriff auf geschützte Ordner anzeigt (Import eigener Videos)
        **{f"NS{ordner}UsageDescription": "tv2m4b liest hier eigene Videos, die du importierst, und speichert "
                                          "Hörbücher, wenn du diesen Ordner als Ziel gewählt hast."
           for ordner in ("DocumentsFolder", "DownloadsFolder", "DesktopFolder", "RemovableVolumes",
                          "NetworkVolumes")},
    },
)
