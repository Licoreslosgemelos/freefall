"""Ventana principal de Freefall para Windows.

Escribe o di lo que quieres que haga, y Freefall mira la pantalla, mueve el
ratón y escribe por ti (modo Real), o te enseña lo que haría sin tocar nada
(modo Simulación). Esc dos veces lo detiene siempre.
"""

from __future__ import annotations

import queue
import re
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from importlib import resources
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .. import __version__
from . import recorder as rec
from . import winsys
from .process import Event, Worker
from .secrets import ENCRYPTED, KeyStore
from .settings import (
    LANGUAGES,
    PROVIDER_BY_VENDOR,
    PROVIDERS,
    STT_AUTO,
    STT_CHOICES,
    child_env,
    data_dir,
    load_settings,
    model_problem,
    resolve_stt,
    run_args,
    save_settings,
    stt_problem,
    transcribe_args,
)

# Colores del icono: azul noche y naranja.
BG = "#171a2e"
PANEL = "#20243d"
FIELD = "#2a2f4d"
TEXT = "#eef0ff"
MUTED = "#9aa0c3"
ACCENT = "#ff5a2a"
ACCENT_DARK = "#d9461c"
DANGER = "#e5484d"
OK = "#3ecf8e"
FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
MONO = "Consolas" if sys.platform == "win32" else "DejaVu Sans Mono"

_TS = re.compile(r"^\[\s*\d+\.\d+\]\s*")


def explain_result(low: str) -> str | None:
    """Una explicación en español del motivo más común de un fallo."""
    if "503" in low or "high demand" in low:
        return "El modelo está saturado (no es tu equipo). Reintenta en unos minutos o cambia de modelo en Ajustes."
    if "429" in low:
        return "Llegaste al límite de uso gratis del proveedor. Espera un rato o activa la facturación."
    if "401" in low or "403" in low:
        return "La clave no corresponde a este proveedor o no es válida. Revísala en Ajustes > Modelo."
    if "404" in low and "not found" in low:
        return "El proveedor no tiene ese modelo. Revisa el nombre en Ajustes > Modelo (en Ollama: ollama pull)."
    if "getaddrinfo" in low or "connecterror" in low or "connection refused" in low:
        return "No hay conexión con el proveedor. Revisa internet (o que Ollama esté abierto)."
    if "timeout" in low:
        return (
            "Se acabó el tiempo de la tarea. Si el modelo es local (Ollama), puede ser demasiado lento en este equipo."
        )
    return None


def local_speech_ready() -> bool:
    try:
        from ..audio import local_speech

        return bool(local_speech.runtime_available() and local_speech.installed("parakeet:v3"))
    except Exception:
        return False


def asset(name: str) -> Path | None:
    try:
        p = resources.files("freefall.gui").joinpath("assets", name)
        return Path(str(p)) if p.is_file() else None
    except Exception:
        return None


class MicButton(tk.Canvas):
    """Botón redondo del micrófono con anillo de nivel."""

    SIZE = 132

    def __init__(self, master, command):
        super().__init__(master, width=self.SIZE, height=self.SIZE, bg=BG, highlightthickness=0, cursor="hand2")
        self.command = command
        self.state_name = "idle"
        self.level = 0.0
        self.bind("<Button-1>", lambda e: self.command())
        self.draw()

    def set_state(self, name: str) -> None:
        self.state_name = name
        self.draw()

    def set_level(self, level: float) -> None:
        self.level = level
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        s = self.SIZE
        c = s / 2
        color = {"idle": ACCENT, "recording": DANGER, "busy": "#5b6190"}.get(self.state_name, ACCENT)
        if self.state_name == "recording":
            r = 50 + 14 * self.level
            self.create_oval(c - r - 6, c - r - 6, c + r + 6, c + r + 6, outline=DANGER, width=3)
        self.create_oval(c - 50, c - 50, c + 50, c + 50, fill=color, outline="")
        # micrófono
        self.create_rectangle(c - 11, c - 28, c + 11, c + 8, fill="white", outline="white")
        self.create_oval(c - 11, c - 36, c + 11, c - 20, fill="white", outline="white")
        self.create_oval(c - 11, c - 4, c + 11, c + 14, fill="white", outline="white")
        self.create_arc(c - 20, c - 18, c + 20, c + 22, start=200, extent=140, style="arc", outline="white", width=3)
        self.create_line(c, c + 22, c, c + 32, fill="white", width=3)
        self.create_line(c - 10, c + 32, c + 10, c + 32, fill="white", width=3)


class Overlay(tk.Toplevel):
    """Pastilla flotante mientras la ventana está oculta: estado y Detener, y
    las confirmaciones de seguridad.

    Nunca se activa ni quita el foco a la aplicación en la que trabaja el
    agente (en Windows, WS_EX_NOACTIVATE), y no aparece en sus capturas. Se
    queda siempre abierta fuera de la pantalla y se mueve a la vista cuando
    hace falta: mostrarla con deiconify la activaría."""

    PARK = "+-3000+-3000"

    def __init__(self, master: "App"):
        super().__init__(master.root)
        self.app = master
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=PANEL, highlightthickness=2, highlightbackground=PANEL)
        self.geometry(self.PARK)
        self.frame = tk.Frame(self, bg=PANEL, padx=14, pady=8)
        self.frame.pack()
        top = tk.Frame(self.frame, bg=PANEL)
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=12, height=12, bg=PANEL, highlightthickness=0)
        self.dot.pack(side="left", padx=(0, 8))
        self.label = tk.Label(top, text="", bg=PANEL, fg=TEXT, font=(FONT, 10), justify="left", wraplength=520)
        self.label.pack(side="left")
        btn = {"relief": "flat", "font": (FONT, 9, "bold"), "cursor": "hand2", "padx": 10}
        # Modo estado
        self.status_btns = tk.Frame(top, bg=PANEL)
        tk.Button(
            self.status_btns,
            text="Detener",
            command=master.stop_all,
            bg=DANGER,
            fg="white",
            activebackground="#c13a3e",
            activeforeground="white",
            **btn,
        ).pack(side="left", padx=(12, 0))
        tk.Button(self.status_btns, text="Mostrar", command=master.show_window, bg=FIELD, fg=TEXT, **btn).pack(
            side="left", padx=(6, 0)
        )
        # Modo confirmación
        self.confirm_box = tk.Frame(self.frame, bg=PANEL)
        self.confirm_text = tk.Label(
            self.confirm_box, text="", bg=PANEL, fg=TEXT, font=(FONT, 10), justify="left", wraplength=520
        )
        self.confirm_text.pack(anchor="w", pady=(6, 6))
        row = tk.Frame(self.confirm_box, bg=PANEL)
        row.pack(anchor="w")
        tk.Button(
            row, text="Sí, permitir (F9)", command=lambda: master.answer_confirm(True), bg=OK, fg="#0b2a1c", **btn
        ).pack(side="left")
        tk.Button(
            row,
            text="No (F10)",
            command=lambda: master.answer_confirm(False),
            bg=DANGER,
            fg="white",
            **btn,
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            self.confirm_box,
            text="Usa F9 o F10: con el ratón Freefall se pausa unos segundos.",
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8),
        ).pack(anchor="w", pady=(6, 0))
        self.status_btns.pack(side="left")
        self.visible = False
        self.update_idletasks()
        winsys.make_no_activate(self)
        winsys.exclude_from_capture(self)

    def _place(self) -> None:
        self.update_idletasks()
        w = self.winfo_reqwidth()
        x = (self.winfo_screenwidth() - w) // 2
        self.geometry(f"+{x}+12")
        self.visible = True

    def show(self, text: str, color: str = ACCENT) -> None:
        self.confirm_box.pack_forget()
        self.status_btns.pack(side="left")
        self.configure(highlightbackground=PANEL)
        self.label.configure(text=text)
        self.dot.delete("all")
        self.dot.create_oval(1, 1, 11, 11, fill=color, outline="")
        self._place()

    def show_confirm(self, text: str, reason: str) -> None:
        self.status_btns.pack_forget()
        self.label.configure(text="Freefall pide permiso")
        self.dot.delete("all")
        self.dot.create_oval(1, 1, 11, 11, fill="#f5a524", outline="")
        self.confirm_text.configure(text=f"{text}\nMotivo: {reason}")
        self.confirm_box.pack(fill="x")
        self.configure(highlightbackground="#f5a524")
        self._place()

    def hide(self) -> None:
        self.geometry(self.PARK)
        self.visible = False

    def winfo_viewable(self) -> bool:  # type: ignore[override]
        return self.visible


class App:
    def __init__(self) -> None:
        winsys.set_dpi_aware()
        winsys.set_app_id()
        self.root = tk.Tk()
        self.root.title("Freefall")
        self.root.configure(bg=BG)
        self.root.geometry("600x720")
        self.root.minsize(520, 620)
        icon = asset("icon.png")
        if icon:
            try:
                self._icon = tk.PhotoImage(file=str(icon))
                self.root.iconphoto(True, self._icon)
            except tk.TclError:
                pass
        self.folder = data_dir()
        self.settings = load_settings(self.folder)
        self.keystore = KeyStore(self.folder)
        self.keys = self.keystore.load()
        self.events: queue.Queue[Event] = queue.Queue()
        self.task: Worker | None = None
        self.transcriber: Worker | None = None
        self.speech_dl: Worker | None = None
        self.recorder = rec.Recorder()
        self.local_ready = False
        self.live_warned = False
        self.hidden_for_run = False
        self.hotkey: winsys.GlobalHotkey | None = None
        self.settings_window: SettingsWindow | None = None
        self.wav_path = Path(tempfile.gettempdir()) / "freefall-voz.wav"
        self.pending_confirm: tuple[int, str] | None = None
        self.confirm_keys: winsys.GlobalHotkey | None = None

        self._style()
        self._build()
        self.overlay = Overlay(self)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(80, self.poll)
        self.root.after(120, self.tick)
        threading.Thread(target=self._check_local, daemon=True).start()
        self.apply_hotkey()
        self.refresh_labels()
        if not self.settings.onboarded:
            self.root.after(400, lambda: self.open_settings(first=True))

    # ------------------------------------------------------------------ UI
    def _style(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=BG, foreground=TEXT, fieldbackground=FIELD, font=(FONT, 10))
        st.configure("TFrame", background=BG)
        st.configure("Panel.TFrame", background=PANEL)
        st.configure("TLabel", background=BG, foreground=TEXT)
        st.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
        st.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        st.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED, font=(FONT, 9))
        st.configure("Title.TLabel", background=BG, foreground=TEXT, font=(FONT, 20, "bold"))
        st.configure("H.TLabel", background=PANEL, foreground=TEXT, font=(FONT, 11, "bold"))
        st.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="white",
            borderwidth=0,
            padding=(16, 8),
            font=(FONT, 10, "bold"),
        )
        st.map("Accent.TButton", background=[("active", ACCENT_DARK), ("disabled", "#5b6190")])
        st.configure("Danger.TButton", background=DANGER, foreground="white", borderwidth=0, padding=(16, 8))
        st.map("Danger.TButton", background=[("active", "#c13a3e"), ("disabled", "#3a3f62")])
        st.configure("Ghost.TButton", background=FIELD, foreground=TEXT, borderwidth=0, padding=(12, 6))
        st.map("Ghost.TButton", background=[("active", "#353b60")])
        st.configure("TCheckbutton", background=PANEL, foreground=TEXT)
        st.map("TCheckbutton", background=[("active", PANEL)])
        st.configure("TRadiobutton", background=BG, foreground=TEXT)
        st.configure("Mode.TRadiobutton", background=PANEL, foreground=TEXT, padding=(10, 6), font=(FONT, 10, "bold"))
        st.map("Mode.TRadiobutton", background=[("selected", ACCENT), ("active", FIELD)])
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=PANEL, foreground=TEXT, padding=(14, 6))
        st.map("TNotebook.Tab", background=[("selected", FIELD)])
        st.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT, arrowcolor=TEXT)
        st.map(
            "TCombobox",
            fieldbackground=[("readonly", FIELD)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", FIELD)],
            selectforeground=[("readonly", TEXT)],
        )
        st.configure("TSpinbox", fieldbackground=FIELD, foreground=TEXT, arrowcolor=TEXT)
        st.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT)
        st.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=FIELD)
        self.root.option_add("*TCombobox*Listbox.background", FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)

    def _build(self) -> None:
        pad = {"padx": 20}
        top = ttk.Frame(self.root)
        top.pack(fill="x", pady=(16, 4), **pad)
        ttk.Label(top, text="Freefall", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="⚙ Ajustes", style="Ghost.TButton", command=self.open_settings).pack(side="right")

        self.status = ttk.Label(self.root, text="", style="Muted.TLabel")
        self.status.pack(anchor="w", **pad)

        # modo
        mode = ttk.Frame(self.root, style="Panel.TFrame", padding=4)
        mode.pack(fill="x", pady=(12, 0), **pad)
        self.live_var = tk.BooleanVar(value=self.settings.live)
        ttk.Radiobutton(
            mode,
            text="Simulación (no toca nada)",
            variable=self.live_var,
            value=False,
            style="Mode.TRadiobutton",
            command=self.on_mode,
        ).pack(side="left", expand=True, fill="x")
        ttk.Radiobutton(
            mode,
            text="Real (usa ratón y teclado)",
            variable=self.live_var,
            value=True,
            style="Mode.TRadiobutton",
            command=self.on_mode,
        ).pack(side="left", expand=True, fill="x")

        # micrófono
        mic = ttk.Frame(self.root)
        mic.pack(pady=(18, 4))
        self.mic = MicButton(mic, self.toggle_voice)
        self.mic.pack()
        self.mic_hint = ttk.Label(self.root, text="", style="Muted.TLabel", justify="center")
        self.mic_hint.pack()

        # texto
        box = ttk.Frame(self.root, style="Panel.TFrame", padding=12)
        box.pack(fill="x", pady=(14, 0), **pad)
        ttk.Label(box, text="¿Qué quieres que haga?", style="H.TLabel").pack(anchor="w")
        self.text = tk.Text(
            box,
            height=3,
            wrap="word",
            bg=FIELD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=(FONT, 11),
            padx=8,
            pady=6,
        )
        self.text.pack(fill="x", pady=(6, 8))
        self.text.bind("<Return>", self._on_enter)
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="Ej.: abre el Bloc de notas y escribe hola", style="PanelMuted.TLabel").pack(side="left")
        self.run_btn = ttk.Button(row, text="Ejecutar ▶", style="Accent.TButton", command=self.run_from_box)
        self.run_btn.pack(side="right")
        self.stop_btn = ttk.Button(row, text="Detener ■", style="Danger.TButton", command=self.stop_all)
        self.stop_btn.pack(side="right", padx=(0, 8))
        self.stop_btn.state(["disabled"])

        # registro
        logf = ttk.Frame(self.root)
        logf.pack(fill="both", expand=True, pady=(14, 6), **pad)
        head = ttk.Frame(logf)
        head.pack(fill="x")
        ttk.Label(head, text="Actividad", style="Muted.TLabel").pack(side="left")
        ttk.Button(head, text="Limpiar", style="Ghost.TButton", command=self.clear_log).pack(side="right")
        self.log = ScrolledText(
            logf, height=8, bg=PANEL, fg=TEXT, relief="flat", font=(MONO, 9), wrap="word", state="disabled"
        )
        self.log.pack(fill="both", expand=True, pady=(4, 0))
        self.log.tag_configure("me", foreground=ACCENT, font=(FONT, 10, "bold"))
        self.log.tag_configure("ok", foreground=OK)
        self.log.tag_configure("err", foreground=DANGER)
        self.log.tag_configure("muted", foreground=MUTED)

        foot = ttk.Frame(self.root)
        foot.pack(fill="x", pady=(0, 12), **pad)
        self.model_label = ttk.Label(foot, text="", style="Muted.TLabel")
        self.model_label.pack(side="left")
        ttk.Label(foot, text=f"v{__version__} · Esc dos veces lo detiene", style="Muted.TLabel").pack(side="right")

    def refresh_labels(self) -> None:
        s = self.settings
        self.live_var.set(s.live)
        self.model_label.configure(text=f"Modelo: {s.provider_spec}")
        hk = s.hotkey if (s.hotkey_enabled and self.hotkey and not self.hotkey.error) else None
        hint = "Pulsa para hablar y vuelve a pulsar al terminar"
        if hk:
            hint += f"\no usa {hk} desde cualquier programa"
        self.mic_hint.configure(text=hint)
        self.set_status()

    def set_status(self, text: str | None = None, color: str | None = None) -> None:
        if text is None:
            busy = self.task and self.task.running
            if busy:
                text = "Trabajando… (Esc dos veces o Detener para parar)"
            elif self.recorder.recording:
                text = "Escuchando… pulsa otra vez para terminar"
            elif self.transcriber and self.transcriber.running:
                text = "Entendiendo lo que dijiste…"
            else:
                problem = model_problem(self.settings, self.keys)
                text = problem or (
                    "Listo · modo Real: actuará de verdad" if self.settings.live else "Listo · modo Simulación"
                )
        self.status.configure(text=text, foreground=color or MUTED)

    def write(self, text: str, tag: str | None = None) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    # -------------------------------------------------------------- acciones
    def _on_enter(self, event):
        if event.state & 0x1:  # Shift+Enter: nueva línea
            return None
        self.run_from_box()
        return "break"

    def on_mode(self) -> None:
        live = bool(self.live_var.get())
        if live and not self.live_warned:
            ok = messagebox.askokcancel(
                "Modo Real",
                "En modo Real Freefall moverá el ratón, hará clic y escribirá en este equipo.\n\n"
                "• Pulsa Esc dos veces para detenerlo en cualquier momento.\n"
                "• Si tocas el ratón o el teclado, se pausa.\n"
                "• Antes de enviar, borrar o pagar te pedirá permiso.\n\n"
                "¿Activar el modo Real?",
                icon="warning",
                parent=self.root,
            )
            if not ok:
                self.live_var.set(False)
                return
            self.live_warned = True
        self.settings.live = live
        save_settings(self.settings, self.folder)
        self.refresh_labels()

    def run_from_box(self) -> None:
        text = self.text.get("1.0", "end").strip()
        if not text:
            self.set_status("Escribe o di primero lo que quieres que haga.", DANGER)
            return
        self.start_task(text)

    def start_task(self, text: str) -> None:
        if self.task and self.task.running:
            self.set_status("Ya hay una tarea en marcha. Detenla primero.", DANGER)
            return
        problem = model_problem(self.settings, self.keys)
        if problem:
            self.set_status(problem, DANGER)
            self.open_settings()
            return
        self.write(f"» {text}", "me")
        args = run_args(self.settings, self.keys, text=text)
        try:
            self.task = Worker(args, child_env(self.keys), self.events, tag="run")
        except OSError as exc:
            self.write(f"No se pudo iniciar Freefall: {exc}", "err")
            return
        self.run_btn.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.mic.set_state("busy")
        self.set_status()
        if self.settings.live and self.settings.hide_while_running:
            self.hidden_for_run = True
            self.root.iconify()
            self.overlay.show("Freefall está trabajando…  (Esc dos veces para parar)")

    def stop_all(self) -> None:
        if self.recorder.recording:
            self.recorder.cancel()
            self.mic.set_state("idle")
            self.overlay.hide()
        for w in (self.task, self.transcriber):
            if w and w.running:
                w.stop()
        self.set_status("Deteniendo…")

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    # ----------------------------------------------------------------- voz
    def hotkey_pressed(self) -> None:
        self.root.after(0, self.toggle_voice)

    def toggle_voice(self) -> None:
        if self.task and self.task.running:
            self.set_status("Espera a que termine la tarea o pulsa Detener.", DANGER)
            return
        if self.transcriber and self.transcriber.running:
            return
        if self.recorder.recording:
            self._finish_recording()
            return
        stt = resolve_stt(self.settings, self.keys, self.local_ready)
        problem = stt_problem(stt, self.keys, self.local_ready)
        if problem:
            self.set_status(problem, DANGER)
            self.write(problem, "err")
            return
        why = rec.available()
        if why:
            self.set_status(why, DANGER)
            return
        try:
            self.recorder.start()
        except rec.RecorderError as exc:
            self.set_status(str(exc), DANGER)
            return
        self.mic.set_state("recording")
        self.set_status()
        if self.root.state() == "iconic" or not self.root.focus_displayof():
            self.overlay.show("Escuchando…  pulsa el atajo otra vez al terminar", DANGER)

    def _finish_recording(self) -> None:
        try:
            seconds = self.recorder.stop(self.wav_path)
        except rec.RecorderError as exc:
            self.mic.set_state("idle")
            self.overlay.hide()
            self.set_status(str(exc), DANGER)
            return
        stt = resolve_stt(self.settings, self.keys, self.local_ready)
        assert stt is not None
        self.mic.set_state("busy")
        self.write(f"(audio de {seconds:.1f} s, transcribiendo con {stt})", "muted")
        try:
            self.transcriber = Worker(
                transcribe_args(stt, self.settings.language, str(self.wav_path)),
                child_env(self.keys),
                self.events,
                tag="transcribe",
            )
        except OSError as exc:
            self.write(f"No se pudo transcribir: {exc}", "err")
            self.mic.set_state("idle")
            return
        if self.overlay.winfo_viewable():
            self.overlay.show("Entendiendo lo que dijiste…")
        self.set_status()

    def tick(self) -> None:
        if self.recorder.recording:
            self.mic.set_level(self.recorder.level)
        self.root.after(80, self.tick)

    # ------------------------------------------------------------- eventos
    def poll(self) -> None:
        try:
            while True:
                self.handle(self.events.get_nowait())
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def handle(self, ev: Event) -> None:
        if ev.kind == "line":
            self.on_line(ev.text)
        elif ev.kind == "control":
            self.on_control(ev.data)
        elif ev.kind == "exit":
            self.on_exit(ev.text, ev.code or 0)

    def on_line(self, line: str) -> None:
        if self.speech_dl and self.speech_dl.running and self.settings_window:
            if self.settings_window.on_speech_line(line):
                return
        text = _TS.sub("", line)
        low = text.lower()
        tag = None
        if low.startswith(("error", "refusing", "traceback")) or "failed" in low:
            tag = "err"
        elif low.startswith(("done", "task done", "ok")) or "done:" in low:
            tag = "ok"
        elif low.startswith(("note:", "provider=", "freefall ")):
            tag = "muted"
        self.write(text, tag)
        if low.startswith("result: error") or low.startswith("result: timeout"):
            hint = explain_result(low)
            if hint:
                self.write("→ " + hint, "err")

    def on_control(self, data: dict) -> None:
        kind = data.get("type")
        if kind == "confirm":
            self.ask_confirm(data)
        elif kind == "transcript":
            text = (data.get("text") or "").strip()
            if not self.hidden_for_run:
                self.overlay.hide()
            if not text:
                self.write("No entendí nada. Prueba otra vez, más cerca del micrófono.", "err")
                return
            self.text.delete("1.0", "end")
            self.text.insert("1.0", text)
            self.write(f"🎤 {text}", "me")
            if self.settings.run_after_voice:
                self.root.after(150, lambda: self.start_task(text))
        elif kind == "confirm_closed":
            if self.pending_confirm and self.pending_confirm[0] == int(data.get("id", -1)):
                self.answer_confirm(False)
        elif kind == "retry":
            self.write(f"{data.get('message')}", "muted")
        elif kind == "transcript_error":
            self.overlay.hide()
            self.write(f"No se pudo transcribir: {data.get('error')}", "err")

    def ask_confirm(self, data: dict) -> None:
        """Confirmación sin activar ninguna ventana: la pastilla flotante y las
        teclas F9 (sí) / F10 (no). Las teclas pulsadas mientras la pregunta está
        abierta no cuentan como que el usuario toma el control."""
        if self.pending_confirm is not None:  # una anterior sin responder: no
            self.answer_confirm(False)
        cid = int(data.get("id", 0))
        self.pending_confirm = (cid, str(data.get("text")))
        self.overlay.show_confirm(str(data.get("text")), str(data.get("reason")))
        self.write(f"? permiso pedido: {data.get('text')} (F9 = sí, F10 = no)", "muted")
        if winsys.IS_WINDOWS:
            self.confirm_keys = winsys.GlobalHotkey(
                "F9/F10",
                lambda name: self.root.after(0, self.answer_confirm, name == "F9"),
                keys=winsys.CONFIRM_KEYS,
            )
            if not self.confirm_keys.start():
                self.write(f"F9/F10 no disponibles ({self.confirm_keys.error}); usa los botones.", "err")
                self.confirm_keys = None
        timeout_ms = int(float(data.get("timeout", 60)) * 1000)
        self.root.after(timeout_ms, lambda: self._confirm_timeout(cid))

    def answer_confirm(self, ok: bool) -> None:
        if self.pending_confirm is None:
            return
        cid, text = self.pending_confirm
        self.pending_confirm = None
        if self.confirm_keys:
            self.confirm_keys.stop()
            self.confirm_keys = None
        if self.task and self.task.running:
            self.task.answer(cid, ok)
            self.overlay.show("Freefall está trabajando…  (Esc dos veces para parar)")
        else:
            self.overlay.hide()
        self.write(("✔ permitido: " if ok else "✖ no permitido: ") + text, "ok" if ok else "err")

    def _confirm_timeout(self, cid: int) -> None:
        if self.pending_confirm and self.pending_confirm[0] == cid:
            self.answer_confirm(False)

    def on_exit(self, tag: str, code: int) -> None:
        if tag == "run":
            if self.pending_confirm is not None:
                self.pending_confirm = None
                if self.confirm_keys:
                    self.confirm_keys.stop()
                    self.confirm_keys = None
            self.run_btn.state(["!disabled"])
            self.stop_btn.state(["disabled"])
            self.mic.set_state("idle")
            self.overlay.hide()
            if self.hidden_for_run:
                self.hidden_for_run = False
                self.show_window()
            if code == 0:
                self.write("✔ Terminado.", "ok")
                self.set_status("Terminado.", OK)
            elif code == 130:
                self.write("■ Detenido.", "muted")
                self.set_status("Detenido.")
            else:
                self.write(f"✖ La tarea no se completó (código {code}). Mira la actividad para ver por qué.", "err")
                self.set_status("La tarea no se completó.", DANGER)
            return
        if tag == "transcribe":
            if not (self.task and self.task.running):
                self.mic.set_state("idle")
                if not self.hidden_for_run:
                    self.overlay.hide()
            self.set_status()
            return
        if tag == "speech" and self.settings_window:
            self.settings_window.on_speech_exit(code)
            threading.Thread(target=self._check_local, daemon=True).start()

    # ------------------------------------------------------------- ajustes
    def _check_local(self) -> None:
        ready = local_speech_ready()
        self.root.after(0, lambda: setattr(self, "local_ready", ready))

    def apply_hotkey(self) -> None:
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None
        if self.settings.hotkey_enabled and winsys.IS_WINDOWS:
            self.hotkey = winsys.GlobalHotkey(self.settings.hotkey, self.hotkey_pressed)
            if not self.hotkey.start():
                self.write(f"Atajo global no disponible: {self.hotkey.error}", "err")

    def open_settings(self, first: bool = False) -> None:
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        self.settings_window = SettingsWindow(self, first=first)

    def settings_saved(self) -> None:
        self.settings.onboarded = True
        save_settings(self.settings, self.folder)
        self.keys = self.keystore.load()
        self.apply_hotkey()
        self.refresh_labels()

    def on_close(self) -> None:
        if self.task and self.task.running:
            if not messagebox.askyesno("Salir", "Hay una tarea en marcha. ¿Detenerla y salir?", parent=self.root):
                return
        for w in (self.task, self.transcriber, self.speech_dl):
            if w and w.running:
                w.stop()
        self.recorder.cancel()
        if self.hotkey:
            self.hotkey.stop()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and any(w and w.running for w in (self.task, self.transcriber)):
            time.sleep(0.1)
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


class SettingsWindow(tk.Toplevel):
    def __init__(self, app: App, first: bool = False):
        super().__init__(app.root)
        self.app = app
        self.title("Ajustes de Freefall")
        self.configure(bg=BG)
        self.geometry("560x560")
        self.transient(app.root)
        s = app.settings
        keys = app.keys

        if first:
            ttk.Label(
                self,
                text="¡Bienvenido! Elige el modelo de IA y pega su clave. Es lo único necesario para empezar.",
                wraplength=500,
                style="TLabel",
                font=(FONT, 11, "bold"),
            ).pack(anchor="w", padx=18, pady=(14, 0))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=14, pady=12)

        # --- Modelo
        m = ttk.Frame(nb, style="Panel.TFrame", padding=16)
        nb.add(m, text="Modelo")
        ttk.Label(m, text="Proveedor", style="H.TLabel").pack(anchor="w")
        self.vendor_labels = {p.label: p.vendor for p in PROVIDERS}
        self.vendor_var = tk.StringVar(value=s.provider.label)
        cb = ttk.Combobox(m, textvariable=self.vendor_var, values=list(self.vendor_labels), state="readonly", width=52)
        cb.pack(anchor="w", pady=(4, 10))
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_vendor())
        ttk.Label(m, text="Modelo (déjalo vacío para usar el recomendado)", style="Panel.TLabel").pack(anchor="w")
        self.model_var = tk.StringVar(value=s.model)
        ttk.Entry(m, textvariable=self.model_var, width=54).pack(anchor="w", pady=(4, 2))
        self.model_hint = ttk.Label(m, text="", style="PanelMuted.TLabel", wraplength=480)
        self.model_hint.pack(anchor="w", pady=(0, 10))
        ttk.Label(m, text="Clave de API", style="Panel.TLabel").pack(anchor="w")
        self.key_vars: dict[str, tk.StringVar] = {v: tk.StringVar(value=keys.get(v, "")) for v in PROVIDER_BY_VENDOR}
        krow = ttk.Frame(m, style="Panel.TFrame")
        krow.pack(anchor="w", fill="x", pady=(4, 2))
        self.key_entry = ttk.Entry(krow, show="•", width=44)
        self.key_entry.pack(side="left")
        self.key_link = ttk.Button(krow, text="Conseguir clave", style="Ghost.TButton", command=self.open_key_url)
        self.key_link.pack(side="left", padx=(8, 0))
        ttk.Label(
            m,
            text=(
                "Se guarda cifrada para tu usuario de Windows y solo se envía a ese proveedor."
                if ENCRYPTED
                else "Aviso: en este sistema la clave se guarda sin cifrar (solo en Windows se cifra)."
            ),
            style="PanelMuted.TLabel",
            wraplength=480,
        ).pack(anchor="w", pady=(2, 12))
        ttk.Label(m, text="Clave de OpenAI (opcional)", style="Panel.TLabel").pack(anchor="w")
        ttk.Entry(m, textvariable=self.key_vars["openai"], show="•", width=54).pack(anchor="w", pady=(4, 2))
        ttk.Label(
            m,
            text="Con ella la voz se transcribe con OpenAI y el control de seguridad usa un modelo rápido. "
            "Sin ella se usa el control local, que no envía nada.",
            style="PanelMuted.TLabel",
            wraplength=480,
        ).pack(anchor="w")

        # --- Voz
        v = ttk.Frame(nb, style="Panel.TFrame", padding=16)
        nb.add(v, text="Voz")
        ttk.Label(v, text="Reconocimiento de voz", style="H.TLabel").pack(anchor="w")
        self.stt_labels = {label: spec for spec, label in STT_CHOICES.items()}
        self.stt_var = tk.StringVar(value=STT_CHOICES.get(s.stt, STT_CHOICES[STT_AUTO]))
        ttk.Combobox(v, textvariable=self.stt_var, values=list(self.stt_labels), state="readonly", width=52).pack(
            anchor="w", pady=(4, 10)
        )
        ttk.Label(v, text="Idioma en el que hablas", style="Panel.TLabel").pack(anchor="w")
        self.lang_labels = {label: code for code, label in LANGUAGES.items()}
        self.lang_var = tk.StringVar(value=LANGUAGES.get(s.language, "Español"))
        ttk.Combobox(v, textvariable=self.lang_var, values=list(self.lang_labels), state="readonly", width=20).pack(
            anchor="w", pady=(4, 14)
        )
        ttk.Label(v, text="Voz sin internet (Parakeet v3, unos 670 MB)", style="H.TLabel").pack(anchor="w")
        drow = ttk.Frame(v, style="Panel.TFrame")
        drow.pack(anchor="w", fill="x", pady=(6, 4))
        self.dl_btn = ttk.Button(drow, text="Descargar", style="Accent.TButton", command=self.download_speech)
        self.dl_btn.pack(side="left")
        self.dl_bar = ttk.Progressbar(drow, length=260, maximum=1.0)
        self.dl_bar.pack(side="left", padx=10)
        self.dl_label = ttk.Label(v, text="", style="PanelMuted.TLabel", wraplength=480)
        self.dl_label.pack(anchor="w")
        self.dl_label.configure(
            text="Ya descargada: tu voz no sale de este equipo." if app.local_ready else "Aún no descargada."
        )
        ttk.Separator(v).pack(fill="x", pady=12)
        self.hk_enabled = tk.BooleanVar(value=s.hotkey_enabled)
        ttk.Checkbutton(v, text="Atajo global para hablar desde cualquier programa", variable=self.hk_enabled).pack(
            anchor="w"
        )
        self.hk_var = tk.StringVar(value=s.hotkey)
        ttk.Entry(v, textvariable=self.hk_var, width=24).pack(anchor="w", pady=(4, 2))
        ttk.Label(v, text="Ejemplos: Ctrl+Alt+Space, Ctrl+Shift+F, Win+Alt+V", style="PanelMuted.TLabel").pack(
            anchor="w"
        )
        self.run_after = tk.BooleanVar(value=s.run_after_voice)
        ttk.Checkbutton(v, text="Ejecutar en cuanto termine de entender lo que dije", variable=self.run_after).pack(
            anchor="w", pady=(10, 0)
        )

        # --- Seguridad
        g = ttk.Frame(nb, style="Panel.TFrame", padding=16)
        nb.add(g, text="Seguridad")
        self.confirm = tk.BooleanVar(value=s.confirm_risky)
        ttk.Checkbutton(
            g, text="Pedir permiso antes de enviar, borrar, pagar o escribir contraseñas", variable=self.confirm
        ).pack(anchor="w")
        self.hide = tk.BooleanVar(value=s.hide_while_running)
        ttk.Checkbutton(g, text="Minimizar esta ventana mientras trabaja en modo Real", variable=self.hide).pack(
            anchor="w", pady=(8, 0)
        )
        ttk.Label(g, text="Máximo de pasos por tarea (0 = automático)", style="Panel.TLabel").pack(
            anchor="w", pady=(14, 2)
        )
        self.turns = tk.IntVar(value=s.max_turns)
        ttk.Spinbox(g, from_=0, to=50, textvariable=self.turns, width=6).pack(anchor="w")
        ttk.Label(
            g,
            text="Siempre: Esc dos veces detiene todo. Si mueves el ratón o tocas el teclado mientras actúa, "
            "se pausa. Las contraseñas nunca se leen.",
            style="PanelMuted.TLabel",
            wraplength=480,
        ).pack(anchor="w", pady=(18, 0))

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=14, pady=(0, 14))
        ttk.Button(bottom, text="Guardar", style="Accent.TButton", command=self.save).pack(side="right")
        ttk.Button(bottom, text="Cancelar", style="Ghost.TButton", command=self.destroy).pack(side="right", padx=8)
        self._current_vendor = s.vendor
        self.on_vendor(initial=True)
        winsys.exclude_from_capture(self)

    def on_vendor(self, initial: bool = False) -> None:
        if not initial:
            self.key_vars[self._current_vendor].set(self.key_entry.get())
        vendor = self.vendor_labels[self.vendor_var.get()]
        if not initial and vendor != self._current_vendor:
            self.model_var.set("")
        self._current_vendor = vendor
        p = PROVIDER_BY_VENDOR[vendor]
        self.key_entry.configure(state="normal")
        self.key_entry.delete(0, "end")
        self.key_entry.insert(0, self.key_vars[vendor].get())
        if not p.needs_key:
            self.key_entry.configure(state="disabled")
        self.key_link.state(["!disabled"] if p.key_url else ["disabled"])
        hint = f"Recomendado: {p.default_model}."
        if p.hint:
            hint += " " + p.hint
        self.model_hint.configure(text=hint)

    def open_key_url(self) -> None:
        p = PROVIDER_BY_VENDOR[self._current_vendor]
        if p.key_url:
            webbrowser.open(p.key_url)

    def download_speech(self) -> None:
        if self.app.speech_dl and self.app.speech_dl.running:
            self.app.speech_dl.stop()
            return
        self.dl_label.configure(text="Descargando… puedes seguir usando Freefall.")
        self.dl_btn.configure(text="Cancelar")
        try:
            self.app.speech_dl = Worker(
                ["speech-model", "install", "parakeet:v3"], child_env({}), self.app.events, tag="speech"
            )
        except OSError as exc:
            self.dl_label.configure(text=f"No se pudo iniciar la descarga: {exc}")

    def on_speech_line(self, line: str) -> bool:
        if not self.winfo_exists():
            return False
        if line.startswith("progress "):
            try:
                self.dl_bar["value"] = float(line.split()[1])
            except (ValueError, IndexError):
                pass
            return True
        if line.startswith("error"):
            self.dl_label.configure(text="Error: " + line[5:].strip())
            return True
        if line.strip() == "ready":
            self.dl_bar["value"] = 1.0
            self.dl_label.configure(text="Lista. Tu voz ya no sale de este equipo.")
            return True
        return False

    def on_speech_exit(self, code: int) -> None:
        if not self.winfo_exists():
            return
        self.dl_btn.configure(text="Descargar")
        if code not in (0,) and "Error" not in self.dl_label.cget("text"):
            self.dl_label.configure(
                text="La descarga no terminó. Esta instalación puede no incluir el motor de voz local; "
                "usa la voz de OpenAI o Gemini."
            )

    def save(self) -> None:
        self.key_vars[self._current_vendor].set(self.key_entry.get())
        s = self.app.settings
        s.vendor = self.vendor_labels[self.vendor_var.get()]
        s.model = self.model_var.get().strip()
        s.stt = self.stt_labels.get(self.stt_var.get(), STT_AUTO)
        s.language = self.lang_labels.get(self.lang_var.get(), "es")
        hk = self.hk_var.get().strip() or s.hotkey
        try:
            winsys.parse_hotkey(hk)
        except ValueError as exc:
            messagebox.showerror("Atajo no válido", str(exc), parent=self)
            return
        s.hotkey = hk
        s.hotkey_enabled = bool(self.hk_enabled.get())
        s.run_after_voice = bool(self.run_after.get())
        s.confirm_risky = bool(self.confirm.get())
        s.hide_while_running = bool(self.hide.get())
        try:
            s.max_turns = max(0, int(self.turns.get()))
        except (tk.TclError, ValueError):
            s.max_turns = 0
        keys = {v: var.get().strip() for v, var in self.key_vars.items() if var.get().strip()}
        try:
            self.app.keystore.save(keys)
        except OSError as exc:
            messagebox.showerror("No se pudo guardar", str(exc), parent=self)
            return
        self.app.settings_saved()
        self.destroy()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--worker"]:
        from .worker import main as worker_main

        return worker_main(argv[1:])
    if argv[:1] == ["--cli"]:  # Freefall.exe --cli doctor, etc.
        from ..cli import main as cli_main

        return cli_main(argv[1:])
    App().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
