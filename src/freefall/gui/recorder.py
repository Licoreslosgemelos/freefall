"""Grabar el micrófono mientras el usuario habla (pulsar y hablar)."""

from __future__ import annotations

import threading
import time
from pathlib import Path

RATE = 16000
MAX_SECONDS = 60.0
MIN_SECONDS = 0.4


class RecorderError(RuntimeError):
    pass


def available() -> str | None:
    """None si se puede grabar; si no, el motivo."""
    try:
        import sounddevice as sd  # noqa: F401
    except Exception as exc:  # sin PortAudio o sin el paquete
        return f"no se puede usar el micrófono ({exc})"
    return None


class Recorder:
    def __init__(self) -> None:
        self._chunks: list[bytes] = []
        self._stream = None
        self._lock = threading.Lock()
        self.started_at = 0.0
        self.level = 0.0  # 0..1, para el indicador de la ventana

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        try:
            import sounddevice as sd
        except Exception as exc:
            raise RecorderError(f"no se puede usar el micrófono ({exc})") from None
        self._chunks = []

        def cb(indata, frames, t, status):  # pragma: no cover - necesita hardware
            data = bytes(indata)
            with self._lock:
                self._chunks.append(data)
            # nivel aproximado para el medidor
            if data:
                import array

                a = array.array("h", data)
                peak = max(abs(min(a)), abs(max(a))) if a else 0
                self.level = min(1.0, peak / 12000)
            if time.monotonic() - self.started_at > MAX_SECONDS:
                raise sd.CallbackStop

        try:
            self._stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=1600, callback=cb)
            self._stream.start()
        except Exception as exc:
            self._stream = None
            raise RecorderError(f"no se pudo abrir el micrófono: {exc}") from None
        self.started_at = time.monotonic()

    def stop(self, path: Path) -> float:
        """Detiene la grabación y guarda un WAV mono de 16 bits. Devuelve los segundos grabados."""
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        with self._lock:
            pcm = b"".join(self._chunks)
            self._chunks = []
        self.level = 0.0
        seconds = len(pcm) / 2 / RATE
        if seconds < MIN_SECONDS:
            raise RecorderError("No se oyó nada. Mantén el micrófono activo mientras hablas.")
        from ..audio.sources import write_wav

        path.parent.mkdir(parents=True, exist_ok=True)
        write_wav(path, pcm, RATE)
        return seconds

    def cancel(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass
        self._chunks = []
        self.level = 0.0
