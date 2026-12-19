"""Funciones de Windows para la ventana: atajo global, ocultar las ventanas
de Freefall en las capturas y nitidez en pantallas con escala (DPI).

Todo es opcional: en otros sistemas estas funciones no hacen nada y la
ventana sigue funcionando (sin atajo global)."""

from __future__ import annotations

import sys
import threading
from typing import Callable

IS_WINDOWS = sys.platform == "win32"

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
_KEYS = {"space": 0x20, "espacio": 0x20, "enter": 0x0D, "tab": 0x09, "pause": 0x13}
_KEYS.update({f"f{i}": 0x6F + i for i in range(1, 13)})


def parse_hotkey(text: str) -> tuple[int, int]:
    """ "Ctrl+Alt+Space" -> (modificadores, código de tecla virtual)."""
    parts = [p.strip().lower() for p in text.replace("-", "+").split("+") if p.strip()]
    if not parts:
        raise ValueError("atajo vacío")
    mods = 0
    for p in parts[:-1]:
        if p not in _MODS:
            raise ValueError(f"modificador desconocido: {p}")
        mods |= _MODS[p]
    key = parts[-1]
    if key in _KEYS:
        vk = _KEYS[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    else:
        raise ValueError(f"tecla desconocida: {key}")
    if mods == 0:
        raise ValueError("el atajo necesita al menos Ctrl, Alt, Shift o Win")
    return mods, vk


class GlobalHotkey:
    """RegisterHotKey en su propio hilo con un bucle de mensajes. `callback`
    se llama desde ese hilo: la ventana lo pasa a su hilo con `after`."""

    def __init__(self, text: str, callback: Callable[[], None]):
        self.text = text
        self.callback = callback
        self._thread_id = 0
        self._ready = threading.Event()
        self.error: str | None = None

    def start(self) -> bool:
        if not IS_WINDOWS:
            self.error = "el atajo global solo funciona en Windows"
            return False
        try:
            mods, vk = parse_hotkey(self.text)
        except ValueError as exc:
            self.error = str(exc)
            return False
        threading.Thread(target=self._loop, args=(mods, vk), name="freefall-hotkey", daemon=True).start()
        self._ready.wait(2.0)
        return self.error is None

    def _loop(self, mods: int, vk: int) -> None:  # pragma: no cover - solo Windows
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
            self.error = f"{self.text} ya lo usa otro programa; elige otro atajo en Ajustes"
            self._ready.set()
            return
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    try:
                        self.callback()
                    except Exception:
                        pass
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if IS_WINDOWS and self._thread_id:  # pragma: no cover - solo Windows
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            self._thread_id = 0


def exclude_from_capture(tk_window) -> bool:
    """Que la ventana no salga en las capturas de pantalla que ve el agente
    (Windows 10 2004 o posterior). Así el modelo no intenta pulsarla."""
    if not IS_WINDOWS:
        return False
    try:  # pragma: no cover - solo Windows
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()
        WDA_EXCLUDEFROMCAPTURE = 0x11
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


def set_dpi_aware() -> None:
    if not IS_WINDOWS:
        return
    try:  # pragma: no cover - solo Windows
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def set_app_id() -> None:
    """Icono propio en la barra de tareas (no el de Python)."""
    if not IS_WINDOWS:
        return
    try:  # pragma: no cover - solo Windows
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Freefall.Windows.GUI")
    except Exception:
        pass
