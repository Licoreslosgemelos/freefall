"""Lanzar y controlar el proceso trabajador desde la ventana."""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .worker import PREFIX

STOP_GRACE_S = 6.0


def worker_command(args: list[str]) -> list[str]:
    """El programa que ejecuta el trabajador.

    Instalado con el instalador (PyInstaller), el propio Freefall.exe hace de
    trabajador con `--worker`. Desde el código fuente o pip, el intérprete de
    Python actual ejecuta el módulo."""
    if getattr(sys, "frozen", False):
        # freefall-cli.exe es de consola: stdout/stdin siempre existen (un
        # .exe sin consola puede no tenerlos). CREATE_NO_WINDOW la oculta.
        cli = Path(sys.executable).with_name("freefall-cli.exe")
        if cli.is_file():
            return [str(cli), "--worker", *args]
        return [sys.executable, "--worker", *args]
    exe = sys.executable
    # pythonw.exe no tiene consola: sirve igual para un hijo con tuberías.
    return [exe, "-m", "freefall.gui.worker", *args]


@dataclass
class Event:
    kind: str  # line | control | exit
    text: str = ""
    data: dict = field(default_factory=dict)
    code: int | None = None


class Worker:
    """Un proceso trabajador. Los eventos llegan a `events` desde un hilo
    lector; la ventana los recoge con `after()` sin bloquearse."""

    def __init__(self, args: list[str], env: dict[str, str], events: "queue.Queue[Event]", tag: str = "run"):
        self.tag = tag
        self.events = events
        flags = 0
        if sys.platform == "win32":  # pragma: no cover - solo Windows
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        self.proc = subprocess.Popen(
            worker_command(args),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
        )
        self._stop_sent = False
        threading.Thread(target=self._pump, name=f"freefall-gui-{tag}", daemon=True).start()

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for raw in self.proc.stdout:
            line = raw.rstrip("\r\n")
            if line.startswith(PREFIX):
                try:
                    data = json.loads(line[len(PREFIX) :])
                except ValueError:
                    self.events.put(Event("line", line))
                    continue
                self.events.put(Event("control", data=data, text=str(data.get("type", ""))))
            elif line.strip():
                self.events.put(Event("line", line))
        code = self.proc.wait()
        self.events.put(Event("exit", code=code, text=self.tag))

    @property
    def running(self) -> bool:
        return self.proc.poll() is None

    def send(self, line: str) -> None:
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError, AssertionError):
            pass

    def answer(self, cid: int, ok: bool) -> None:
        self.send(f"confirm {cid} {'yes' if ok else 'no'}")

    def stop(self) -> None:
        """Parada ordenada (como Ctrl+C: suelta las teclas pulsadas); si no
        termina a tiempo, se corta el proceso."""
        if not self.running:
            return
        if not self._stop_sent:
            self._stop_sent = True
            self.send("stop")
            threading.Timer(STOP_GRACE_S, self.kill).start()

    def kill(self) -> None:
        if self.running:
            try:
                self.proc.kill()
            except OSError:
                pass
