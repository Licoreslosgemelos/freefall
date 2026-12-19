# PyInstaller: dos programas que comparten la misma carpeta.
#   Freefall.exe      la ventana (sin consola)
#   freefall-cli.exe  el trabajador que la ventana lanza, y la línea de comandos
# Uso (desde la raíz del repositorio, en Windows):
#   pyinstaller --noconfirm packaging/windows-gui/freefall-gui.spec
# -*- mode: python ; coding: utf-8 -*-

import os

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

HERE = os.path.abspath(SPECPATH)  # noqa: F821 (PyInstaller lo define)
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ICON = os.path.join(ROOT, "src", "freefall", "gui", "assets", "icon.ico")

# Freefall importa proveedores, decisores y backends bajo demanda: se incluyen todos.
hidden = collect_submodules("freefall")
datas = collect_data_files("freefall")
binaries = []

for pkg in ("mss", "PIL", "websockets", "httpx", "pydantic", "uvicorn", "starlette", "msgpack"):
    hidden += collect_submodules(pkg)
# mcp.cli necesita typer (no es una dependencia) y sale con sys.exit al importarse.
hidden += collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli"))

# Micrófono (PortAudio viene dentro de _sounddevice_data).
for pkg in ("sounddevice", "_sounddevice_data"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hidden += h
    except Exception:
        pass

# Voz sin internet (opcional): si el motor no está instalado, la ventana ofrece
# la voz de OpenAI o Gemini.
for pkg in ("onnx_asr", "onnxruntime"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hidden += h
    except Exception:
        pass

excludes = ["pytest", "IPython", "matplotlib", "pyobjc", "objc", "Quartz", "AppKit"]


def analysis(script):
    return Analysis(  # noqa: F821
        [os.path.join(HERE, script)],
        pathex=[os.path.join(ROOT, "src")],
        binaries=binaries,
        datas=datas,
        hiddenimports=hidden,
        excludes=excludes,
        noarchive=False,
    )


gui = analysis("gui_entry.py")
cli = analysis("cli_entry.py")

gui_exe = EXE(  # noqa: F821
    PYZ(gui.pure),  # noqa: F821
    gui.scripts,
    [],
    exclude_binaries=True,
    name="Freefall",
    console=False,
    icon=ICON,
    upx=False,
)
cli_exe = EXE(  # noqa: F821
    PYZ(cli.pure),  # noqa: F821
    cli.scripts,
    [],
    exclude_binaries=True,
    name="freefall-cli",
    console=True,
    icon=ICON,
    upx=False,
)

COLLECT(  # noqa: F821
    gui_exe,
    gui.binaries,
    gui.datas,
    cli_exe,
    cli.binaries,
    cli.datas,
    name="Freefall",
    upx=False,
)
