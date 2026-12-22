"""Proceso trabajador que la ventana lanza para cada tarea.

    python -m freefall.gui.worker run ...         # igual que `freefall run`
    python -m freefall.gui.worker transcribe --stt SPEC --stt-language es audio.wav
    python -m freefall.gui.worker speech-model install parakeet:v3

Protocolo con la ventana (una línea por mensaje):
- stdout: las líneas normales de Freefall, más mensajes de control que empiezan
  por `@@freefall ` seguidos de JSON (confirmaciones, transcripciones).
- stdin: `stop` detiene la ejecución como Ctrl+C (suelta las teclas que el
  agente tenga pulsadas); `confirm <id> yes|no` responde una confirmación.
"""

from __future__ import annotations

import _thread
import argparse
import asyncio
import json
import os
import signal
import sys
import threading
import time

PREFIX = "@@freefall "
RETRY_WAITS_S = (3.0, 8.0, 15.0)


def is_busy_error(exc: BaseException) -> bool:
    """Saturación o límite temporal del proveedor (vale la pena reintentar)."""
    text = str(exc).lower()
    return any(t in text for t in ("503", "429", "high demand", "overloaded", "rate limit", "unavailable"))


def friendly_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    if "getaddrinfo" in low or "connecterror" in low or "name resolution" in low:
        return "Sin conexión a internet (no se pudo contactar al servicio). " + text
    if "503" in low or "high demand" in low:
        return "El modelo está saturado ahora mismo; prueba en unos minutos u otro modelo en Ajustes. " + text
    if "429" in low:
        return "Llegaste al límite de uso del proveedor; espera un poco. " + text
    if "401" in low or "403" in low:
        return "La clave no es válida para este proveedor; revísala en Ajustes > Modelo. " + text
    return text


CONFIRM_TIMEOUT_S = 60.0


def emit(kind: str, **fields) -> None:
    print(PREFIX + json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)


class Control:
    """Lee stdin en un hilo: órdenes de parada y respuestas a confirmaciones."""

    def __init__(self, stream=None):
        self.stream = stream if stream is not None else sys.stdin
        self.answers: dict[int, bool] = {}
        self.events: dict[int, threading.Event] = {}
        self.lock = threading.Lock()
        self.next_id = 1
        self.stopped = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._read, name="freefall-gui-control", daemon=True).start()

    def _read(self) -> None:
        for raw in self.stream:
            line = raw.strip()
            if line == "stop":
                self.stop()
            elif line.startswith("confirm "):
                parts = line.split()
                if len(parts) == 3 and parts[1].isdigit():
                    self.answer(int(parts[1]), parts[2] == "yes")
        # La ventana se cerró: no seguir actuando sin nadie mirando. Solo
        # cuando la lanzó la ventana; desde una terminal stdin puede estar vacío.
        if os.environ.get("FREEFALL_GUI_PARENT") == "1":
            self.stop()

    def stop(self) -> None:
        if self.stopped.is_set():
            return
        self.stopped.set()
        with self.lock:
            for ev in self.events.values():
                ev.set()  # las confirmaciones pendientes cuentan como "no"
        # Como Ctrl+C: asyncio cancela la tarea y `freefall run` suelta las
        # teclas pulsadas. En POSIX una señal real despierta el bucle; en
        # Windows el bucle Proactor se despierta con interrupt_main (escribe
        # en su wakeup fd).
        try:
            if sys.platform == "win32":
                _thread.interrupt_main(signal.SIGINT)
            else:
                os.kill(os.getpid(), signal.SIGINT)
        except Exception:
            pass

    def answer(self, cid: int, ok: bool) -> None:
        with self.lock:
            ev = self.events.get(cid)
            if ev is None:
                return
            self.answers[cid] = ok
            ev.set()

    def ask(self, text: str, reason: str, timeout: float = CONFIRM_TIMEOUT_S) -> bool:
        """Bloquea hasta la respuesta de la ventana; sin respuesta es "no"."""
        if self.stopped.is_set():
            return False
        with self.lock:
            cid = self.next_id
            self.next_id += 1
            ev = self.events[cid] = threading.Event()
        emit("confirm", id=cid, text=text, reason=reason, timeout=timeout)
        ev.wait(timeout)
        with self.lock:
            self.events.pop(cid, None)
            ok = self.answers.pop(cid, False)
        if not ok:
            emit("confirm_closed", id=cid)
        return ok and not self.stopped.is_set()


def install_confirm(control: Control) -> None:
    """Sustituye la pregunta en la terminal de `freefall run` por un cuadro de
    diálogo en la ventana."""
    from .. import safety
    from ..commands import describe_command

    async def gui_confirm(cmd, verdict) -> bool:
        return await asyncio.to_thread(control.ask, describe_command(cmd), verdict.reason)

    safety.terminal_confirm = gui_confirm


async def _transcribe(path: str, stt_spec: str, language: str) -> str:
    from ..audio.sources import read_wav
    from ..audio.stt import make_stt, normalize_language
    from ..audio.utterance import clean_transcript
    from ..config import load_config

    cfg = load_config(None, {"stt": stt_spec, "stt_language": language})
    cfg.stt_language = normalize_language(cfg.stt_language)
    stt = make_stt(cfg.stt, cfg)
    pcm, rate = read_wav(path)
    return clean_transcript(await stt.transcribe(pcm, rate))


def cmd_transcribe(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="freefall-gui-worker transcribe")
    p.add_argument("--stt", required=True)
    p.add_argument("--stt-language", default="")
    p.add_argument("wav")
    a = p.parse_args(argv)
    if a.stt.startswith(("parakeet:", "canary:", "whisper:")):
        from ..audio import local_speech

        why = local_speech.problem(a.stt)
        if why:
            emit("transcript_error", error=why)
            return 2
    text = None
    for attempt, wait in enumerate((*RETRY_WAITS_S, None), 1):
        try:
            text = asyncio.run(_transcribe(a.wav, a.stt, a.stt_language))
            break
        except Exception as exc:
            if wait is None or not is_busy_error(exc):
                emit("transcript_error", error=friendly_error(exc))
                return 1
            emit("retry", message=f"El servicio de voz está saturado; reintento {attempt} en {wait:g} s…")
            time.sleep(wait)
    emit("transcript", text=text)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except Exception:
            pass
    if not argv:
        print("uso: worker run|transcribe|speech-model ...", file=sys.stderr)
        return 2
    if argv[0] == "transcribe":
        return cmd_transcribe(argv[1:])
    control = Control()
    control.start()
    if argv[0] == "run":
        install_confirm(control)
    from ..cli import main as cli_main

    try:
        return int(cli_main(argv) or 0)
    except KeyboardInterrupt:
        print("detenido", flush=True)
        return 130


def frozen_cli_main() -> int:
    """freefall-cli.exe del instalador: `--worker ...` para la ventana; si no,
    la línea de comandos normal (`freefall-cli doctor`, `speech-model`...)."""
    argv = sys.argv[1:]
    if argv[:1] == ["--worker"]:
        return main(argv[1:])
    from ..cli import main as cli_main

    return int(cli_main(argv) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
