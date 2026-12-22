"""Ajustes de la ventana y cómo se convierten en una línea de `freefall run`.

Todo lo que decide qué se ejecuta vive aquí, sin tkinter, para poder
probarlo en cualquier sistema (tests/test_gui_settings.py).
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from ..config import DEFAULT_KEY_ENVS


@dataclass(frozen=True)
class Provider:
    vendor: str
    label: str
    default_model: str
    needs_key: bool = True
    key_url: str = ""
    hint: str = ""


PROVIDERS: list[Provider] = [
    Provider(
        "openrouter",
        "OpenRouter (recomendado: un solo pago, muchos modelos)",
        "anthropic/claude-haiku-5.5",
        key_url="https://openrouter.ai/keys",
    ),
    Provider("openai", "OpenAI", "gpt-6-luna", key_url="https://platform.openai.com/api-keys"),
    Provider("anthropic", "Anthropic (Claude)", "claude-haiku-5-5", key_url="https://console.anthropic.com/"),
    Provider("gemini", "Google Gemini", "gemini-3.1-flash-lite", key_url="https://aistudio.google.com/apikey"),
    Provider(
        "ollama",
        "Ollama (modelo en este equipo, sin internet)",
        "qwen3-vl:4b-instruct",
        needs_key=False,
        hint="Instala Ollama y ejecuta: ollama pull qwen3-vl:4b-instruct",
    ),
    Provider(
        "fake",
        "Demostración (sin clave, solo simula)",
        "demo",
        needs_key=False,
        hint="Modelo de prueba: no mira la pantalla y nunca actúa de verdad.",
    ),
]
PROVIDER_BY_VENDOR = {p.vendor: p for p in PROVIDERS}

# Reconocimiento de voz para pulsar y hablar.
STT_AUTO = "auto"
STT_CHOICES: dict[str, str] = {
    STT_AUTO: "Automático",
    "parakeet:v3": "En este equipo (sin internet, descarga única)",
    "openai:gpt-4o-mini-transcribe": "OpenAI (necesita clave de OpenAI)",
    "gemini:gemini-3.1-flash-lite": "Google Gemini (necesita clave de Gemini)",
}

LANGUAGES: dict[str, str] = {
    "es": "Español",
    "en": "Inglés",
    "pt": "Portugués",
    "fr": "Francés",
    "de": "Alemán",
    "it": "Italiano",
}

DEFAULT_HOTKEY = "Ctrl+Alt+Space"


@dataclass
class Settings:
    vendor: str = "openrouter"
    model: str = ""  # vacío: el modelo por defecto del proveedor
    stt: str = STT_AUTO
    language: str = "es"
    live: bool = False  # False: simulación (no toca nada)
    confirm_risky: bool = True  # preguntar antes de enviar, borrar, pagar...
    hotkey_enabled: bool = True
    hotkey: str = DEFAULT_HOTKEY
    run_after_voice: bool = True  # ejecutar en cuanto termina de transcribir
    hide_while_running: bool = True
    max_turns: int = 0  # 0: el valor por defecto de Freefall
    onboarded: bool = False

    @property
    def provider(self) -> Provider:
        return PROVIDER_BY_VENDOR.get(self.vendor, PROVIDERS[0])

    @property
    def provider_spec(self) -> str:
        return f"{self.provider.vendor}:{(self.model or '').strip() or self.provider.default_model}"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: dict) -> Settings:
        known = {f.name: f for f in fields(cls)}
        clean = {}
        defaults = cls()
        for name, value in (data or {}).items():
            if name in known and isinstance(value, type(getattr(defaults, name))):
                clean[name] = value
        s = cls(**clean)
        if s.vendor not in PROVIDER_BY_VENDOR:
            s.vendor = defaults.vendor
        if s.stt not in STT_CHOICES:
            s.stt = STT_AUTO
        if s.language not in LANGUAGES:
            s.language = "es"
        return s


def data_dir() -> Path:
    """%APPDATA%\\Freefall en Windows, ~/.config/freefall-gui en otros sistemas."""
    override = os.environ.get("FREEFALL_GUI_HOME")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "Freefall"
    return Path.home() / ".config" / "freefall-gui"


def load_settings(folder: Path | None = None) -> Settings:
    path = (folder or data_dir()) / "gui.json"
    try:
        return Settings.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return Settings()


def save_settings(settings: Settings, folder: Path | None = None) -> None:
    folder = folder or data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "gui.json.tmp"
    tmp.write_text(settings.to_json(), encoding="utf-8")
    os.replace(tmp, folder / "gui.json")


def key_env(vendor: str) -> str | None:
    names = DEFAULT_KEY_ENVS.get(vendor)
    return names[0] if names else None


def resolve_stt(settings: Settings, keys: dict[str, str], local_ready: bool) -> str | None:
    """El reconocimiento de voz que se usará, o None si no hay ninguno posible."""
    if settings.stt != STT_AUTO:
        return settings.stt
    if local_ready:
        return "parakeet:v3"
    if keys.get("openai"):
        return "openai:gpt-4o-mini-transcribe"
    if keys.get("gemini"):
        # El mismo modelo de Gemini elegido en Ajustes: si uno está saturado,
        # cambiarlo arregla la voz y las tareas a la vez.
        model = settings.model.strip() if settings.vendor == "gemini" and settings.model.strip() else ""
        return f"gemini:{model or 'gemini-3.1-flash-lite'}"
    return None


def stt_problem(spec: str | None, keys: dict[str, str], local_ready: bool) -> str | None:
    if spec is None:
        return (
            "No hay reconocimiento de voz disponible. En Ajustes > Voz descarga la voz sin internet "
            "o guarda una clave de OpenAI o de Gemini."
        )
    vendor = spec.split(":", 1)[0]
    if spec == "parakeet:v3" and not local_ready:
        return "La voz sin internet aún no está descargada. Ve a Ajustes > Voz y pulsa Descargar."
    if vendor in ("openai", "gemini") and not keys.get(vendor):
        return f"Para usar la voz de {vendor.capitalize()} guarda su clave en Ajustes > Modelo."
    return None


def decider_spec(keys: dict[str, str]) -> str:
    """El modelo rápido que juzga el riesgo de cada paso. Sin clave de OpenAI
    se usa el comprobador local, que no envía nada a ningún servicio."""
    return "openai:gpt-6-luna" if keys.get("openai") else "local"


def model_problem(settings: Settings, keys: dict[str, str]) -> str | None:
    p = settings.provider
    if p.needs_key and not keys.get(p.vendor):
        return f"Falta la clave de {p.label.split(' (')[0]}. Ábrela en Ajustes > Modelo."
    if settings.live and p.vendor == "fake":
        return "El modelo de demostración no puede actuar de verdad. Elige otro modelo o usa el modo Simulación."
    return None


def run_args(settings: Settings, keys: dict[str, str], *, text: str) -> list[str]:
    """Argumentos de `freefall run` (sin el programa)."""
    args = [
        "run",
        "--provider",
        settings.provider_spec,
        "--decider",
        decider_spec(keys),
        "--text",
        text,
    ]
    if settings.live:
        args += ["--live", "--yes-live"]
    else:
        args += ["--dry-run", "--no-tap"]
    if not settings.confirm_risky:
        args.append("--no-confirm")
    if settings.max_turns > 0:
        args += ["--max-turns", str(settings.max_turns)]
    return args


def transcribe_args(stt: str, language: str, wav: str) -> list[str]:
    return ["transcribe", "--stt", stt, "--stt-language", language, wav]


def child_env(keys: dict[str, str], base: dict[str, str] | None = None) -> dict[str, str]:
    """Entorno del proceso trabajador: el del usuario más las claves guardadas.
    Una clave guardada en la ventana gana a la del entorno."""
    env = dict(os.environ if base is None else base)
    for vendor, key in keys.items():
        name = key_env(vendor)
        if name and key:
            env[name] = key
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["FREEFALL_GUI_PARENT"] = "1"
    return env
