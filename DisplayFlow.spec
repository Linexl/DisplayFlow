# -*- mode: python ; coding: utf-8 -*-
"""
DisplayFlow — Optimized PyInstaller Build Spec
Bundles only the Qt/Fluent/Python modules actually used by DisplayFlow,
stripping heavy unused components (opengl32sw, multimedia/ffmpeg, QML/Quick,
WebEngine, Pdf, unused translations, and unused image format plugins).
"""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = [
    "screen_brightness_control",
    "vdf",
    "astral",
    "astral.sun",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtXml",
    "qfluentwidgets._rc.resource",
] + collect_submodules("screen_brightness_control")

excludes = [
    # Unused dependencies & stdlib modules
    "PIL",
    "Pillow",
    "monitorcontrol",
    "tkinter",
    "_tkinter",
    "unittest",
    "pydoc",
    "doctest",
    "test",
    "pythonwin",
    "pywin",
    "adodbapi",
    "isapi",
    # Unused Fluent / Frameless submodules
    "qfluentwidgets.multimedia",
    "qframelesswindow.webengine",
    # Unused PySide6 modules
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtCharts",
    "PySide6.QtBluetooth",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtPrintSupport",
    "PySide6.QtDBus",
    "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtWebSockets",
]

# Post-analysis strip prefixes/substrings (matched case-insensitively on normalized paths)
_STRIP_BINARY_PREFIXES = (
    "opengl32sw.dll",
    "avcodec",
    "avformat",
    "avutil",
    "swscale",
    "swresample",
    "qt6multimedia",
    "qt6network",
    "qt6pdf",
    "qt6qml",
    "qt6quick",
    "qt6webengine",
    "qt6opengl",
    "qt6sql",
    "qt6shadertools",
    "qt6virtualkeyboard",
    "qt6dbus",
    "qt6printsupport",
    "qgif.dll",
    "qtiff.dll",
    "qwebp.dll",
    "qwbmp.dll",
    "qtga.dll",
    "qicns.dll",
    "qpdf.dll",
    "pywin32.chm",
)

_STRIP_DATA_PARTS = (
    "pyside6/translations/",
    "pywin32.chm",
)


def _should_keep_binary(entry):
    name = entry[0].replace("\\", "/").lower()
    base = name.rsplit("/", 1)[-1]
    return not base.startswith(_STRIP_BINARY_PREFIXES)


def _should_keep_data(entry):
    name = entry[0].replace("\\", "/").lower()
    return not any(part in name for part in _STRIP_DATA_PARTS)


a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("assets", "assets"),
        ("lang", "lang"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

a.binaries = [b for b in a.binaries if _should_keep_binary(b)]
a.datas = [d for d in a.datas if _should_keep_data(d)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DisplayFlow",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DisplayFlow",
)
