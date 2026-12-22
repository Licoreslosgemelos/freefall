"""Freefall para Windows: la lógica de la ventana, sin abrir ninguna ventana."""

from __future__ import annotations

import io
import os
import queue
import sys
import threading
import time

import pytest

from freefall.gui import settings as S
from freefall.gui import winsys
from freefall.gui.process import Worker, worker_command
from freefall.gui.secrets import KeyStore
from freefall.gui.worker import PREFIX, Control


def test_run_args_dry_run_by_default():
    s = S.Settings()
    args = S.run_args(s, {"openrouter": "k"}, text="abre el bloc de notas")
    assert args[:3] == ["run", "--provider", "openrouter:anthropic/claude-haiku-5.5"]
    assert "--dry-run" in args and "--live" not in args
    assert args[args.index("--text") + 1] == "abre el bloc de notas"
    assert args[args.index("--decider") + 1] == "local"  # sin clave de OpenAI nada sale al comprobador


def test_run_args_live_and_options():
    s = S.Settings(vendor="anthropic", model="claude-x", live=True, confirm_risky=False, max_turns=12)
    args = S.run_args(s, {"anthropic": "k", "openai": "o"}, text="hola")
    assert "anthropic:claude-x" in args
    assert "--live" in args and "--yes-live" in args and "--dry-run" not in args
    assert "--no-confirm" in args
    assert args[args.index("--max-turns") + 1] == "12"
    assert args[args.index("--decider") + 1] == "openai:gpt-6-luna"


def test_model_problem():
    assert S.model_problem(S.Settings(vendor="openai"), {}) is not None
    assert S.model_problem(S.Settings(vendor="openai"), {"openai": "k"}) is None
    assert S.model_problem(S.Settings(vendor="ollama"), {}) is None
    assert "demostración" in S.model_problem(S.Settings(vendor="fake", live=True), {})


def test_resolve_stt_auto():
    s = S.Settings()
    assert S.resolve_stt(s, {}, local_ready=True) == "parakeet:v3"
    assert S.resolve_stt(s, {"openai": "k"}, local_ready=False) == "openai:gpt-4o-mini-transcribe"
    assert S.resolve_stt(s, {"gemini": "k"}, local_ready=False).startswith("gemini:")
    assert S.resolve_stt(s, {}, local_ready=False) is None
    assert S.stt_problem(None, {}, False)
    assert S.stt_problem("parakeet:v3", {}, False)
    assert S.stt_problem("openai:gpt-4o-mini-transcribe", {}, False)
    assert S.stt_problem("openai:gpt-4o-mini-transcribe", {"openai": "k"}, False) is None


def test_settings_roundtrip_and_bad_values(tmp_path):
    s = S.Settings(vendor="gemini", live=True, language="pt")
    S.save_settings(s, tmp_path)
    assert S.load_settings(tmp_path) == s
    bad = S.Settings.from_dict({"vendor": "nope", "live": "yes", "stt": "x", "language": "zz", "unknown": 1})
    assert bad.vendor == "openrouter" and bad.live is False and bad.stt == S.STT_AUTO and bad.language == "es"
    assert S.load_settings(tmp_path / "missing") == S.Settings()


def test_child_env_injects_keys_and_never_drops_user_env():
    env = S.child_env({"openrouter": "sk-or", "anthropic": "sk-ant"}, base={"PATH": "x", "OPENROUTER_API_KEY": "old"})
    assert env["OPENROUTER_API_KEY"] == "sk-or"
    assert env["ANTHROPIC_API_KEY"] == "sk-ant"
    assert env["PATH"] == "x"
    assert env["FREEFALL_GUI_PARENT"] == "1"


def test_keystore_roundtrip(tmp_path):
    ks = KeyStore(tmp_path)
    assert ks.load() == {}
    ks.set("openai", " sk-1 ")
    ks.set("gemini", "g")
    assert ks.load() == {"openai": "sk-1", "gemini": "g"}
    ks.set("gemini", "")
    assert ks.load() == {"openai": "sk-1"}
    (tmp_path / "keys.dat").write_bytes(b"garbage")
    assert ks.load() == {}


def test_parse_hotkey():
    assert winsys.parse_hotkey("Ctrl+Alt+Space") == (winsys.MOD_CONTROL | winsys.MOD_ALT, 0x20)
    assert winsys.parse_hotkey("ctrl+shift+f") == (winsys.MOD_CONTROL | winsys.MOD_SHIFT, ord("F"))
    assert winsys.parse_hotkey("Win+Alt+F5")[1] == 0x74
    for bad in ("", "Space", "Hyper+X", "Ctrl+Nope"):
        with pytest.raises(ValueError):
            winsys.parse_hotkey(bad)


def test_control_confirm_yes_no_and_timeout(capsys):
    r, w = os.pipe()
    stream = os.fdopen(r, "r")
    writer = os.fdopen(w, "w")
    c = Control(stream)
    c.start()
    results = []

    def ask():
        results.append(c.ask("type hola", "texto", timeout=5))

    t = threading.Thread(target=ask)
    t.start()
    for _ in range(50):
        if c.events:
            break
        time.sleep(0.02)
    writer.write("confirm 1 yes\n")
    writer.flush()
    t.join(5)
    assert results == [True]
    assert c.ask("borrar", "riesgo", timeout=0.1) is False  # sin respuesta: no
    out = capsys.readouterr().out
    assert PREFIX in out and '"type": "confirm"' in out
    writer.close()


def test_control_stop_interrupts_main_thread():
    c = Control(io.StringIO("stop\n"))
    with pytest.raises(KeyboardInterrupt):
        c.start()
        time.sleep(2)
    assert c.stopped.is_set()
    assert c.ask("x", "y", timeout=1) is False  # tras detener, todo es "no"


def test_worker_transcribe_end_to_end(tmp_path):
    from freefall.audio.sources import write_wav

    wav = tmp_path / "v.wav"
    write_wav(wav, b"\x00\x10" * 16000, 16000)
    events: queue.Queue = queue.Queue()
    w = Worker(S.transcribe_args("fake:hola", "es", str(wav)), S.child_env({}), events, tag="transcribe")
    got = []
    deadline = time.time() + 60
    while time.time() < deadline:
        ev = events.get(timeout=60)
        got.append(ev)
        if ev.kind == "exit":
            break
    controls = [e.data for e in got if e.kind == "control"]
    assert controls and controls[0]["type"] == "transcript" and controls[0]["text"] == "hola"
    assert got[-1].code == 0
    assert not w.running


def test_worker_command_source_vs_frozen(monkeypatch):
    assert worker_command(["run"])[1:3] == ["-m", "freefall.gui.worker"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert worker_command(["run"]) == [sys.executable, "--worker", "run"]


def test_voice_follows_the_chosen_gemini_model():
    s = S.Settings(vendor="gemini", model="gemini-4-hydrogen")
    assert S.resolve_stt(s, {"gemini": "k"}, local_ready=False) == "gemini:gemini-4-hydrogen"
    s = S.Settings(vendor="gemini")
    assert S.resolve_stt(s, {"gemini": "k"}, local_ready=False) == "gemini:gemini-3.1-flash-lite"


def test_busy_errors_and_friendly_text():
    from freefall.gui.worker import friendly_error, is_busy_error

    assert is_busy_error(RuntimeError("STT HTTP 503: This model is currently experiencing high demand"))
    assert is_busy_error(RuntimeError("HTTP 429 rate limit"))
    assert not is_busy_error(RuntimeError("HTTP 401 bad key"))
    assert "Sin conexión" in friendly_error(OSError("[Errno 11001] getaddrinfo failed"))
    assert "clave" in friendly_error(RuntimeError("HTTP 401"))


def test_transcribe_retries_when_busy(tmp_path, monkeypatch, capsys):
    from freefall.audio.sources import write_wav
    from freefall.gui import worker

    wav = tmp_path / "v.wav"
    write_wav(wav, b"\x00\x10" * 16000, 16000)
    calls = []

    async def flaky(path, spec, lang):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("STT HTTP 503: high demand")
        return "hola"

    monkeypatch.setattr(worker, "_transcribe", flaky)
    monkeypatch.setattr(worker, "RETRY_WAITS_S", (0.0, 0.0, 0.0))
    monkeypatch.setattr(worker.time, "sleep", lambda s: None)
    assert worker.cmd_transcribe(["--stt", "gemini:x", str(wav)]) == 0
    out = capsys.readouterr().out
    assert len(calls) == 3 and '"retry"' in out and '"text": "hola"' in out
