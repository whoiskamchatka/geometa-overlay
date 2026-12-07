"""Settings: defaults <- config.toml <- preset <- command-line overrides.

Everything a user may want to change lives in config.toml (see config.example.toml).
API keys never go into config.toml: they are read from environment variables or a .env file
next to config.toml.
"""
from __future__ import annotations

import copy
import dataclasses
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .plan import TIERS, Plan, make_plan, scale_value

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

LEVELS = ("country", "region", "city")
POINT_STRATEGIES = ("probable",)
THINKING = ("auto", "off")
PROVIDER_TYPES = ("claude_code", "anthropic", "openai_compat")
RESPONSE_FORMATS = ("json_schema", "json_object", "none")

# Models behind the "fast" and "strong" tiers the sliders may switch to, per provider type.
# A stage can set its own with fast_model / strong_model; unknown types keep the stage model.
TIER_MODELS: dict[str, dict[str, str]] = {
    "claude_code": {"fast": "haiku", "strong": "opus"},
    "anthropic": {"fast": "claude-haiku-5-5", "strong": "claude-opus-5-5"},
}

# Ready-made provider profiles. A stage only has to name one of them and a model.
# config.toml can change any field or add new profiles under [providers.<name>].
BUILTIN_PROVIDERS: dict[str, dict] = {
    "claude_code": {"type": "claude_code"},
    "anthropic": {"type": "anthropic", "api_key_env": "ANTHROPIC_API_KEY", "fallbacks": True},
    "openai": {"type": "openai_compat", "base_url": "https://api.openai.com/v1",
               "api_key_env": "OPENAI_API_KEY", "response_format": "json_schema",
               "max_tokens_param": "max_completion_tokens"},
    "openrouter": {"type": "openai_compat", "base_url": "https://openrouter.ai/api/v1",
                   "api_key_env": "OPENROUTER_API_KEY", "response_format": "json_object"},
    "gemini": {"type": "openai_compat", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
               "api_key_env": "GEMINI_API_KEY", "response_format": "json_object"},
    "groq": {"type": "openai_compat", "base_url": "https://api.groq.com/openai/v1",
             "api_key_env": "GROQ_API_KEY", "response_format": "json_object"},
    "ollama": {"type": "openai_compat", "base_url": "http://localhost:11434/v1",
               "api_key_env": "", "response_format": "json_object"},
    "lmstudio": {"type": "openai_compat", "base_url": "http://localhost:1234/v1",
                 "api_key_env": "", "response_format": "none"},
}

DEFAULTS: dict = {
    "preset": "",
    "level": "city",
    "speed": 3,
    "accuracy": 3,
    "point_strategy": "probable",
    "eyes": {"provider": "claude_code", "model": "sonnet", "effort": "low", "thinking": "auto",
             "max_tokens": 8000},
    "locate": {"provider": "claude_code", "model": "sonnet", "effort": "low", "thinking": "auto",
               "max_tokens": 8000},
    "hotkeys": {"analyze": "F8", "hide": "F9", "settings": "Ctrl+F8", "quit": "Ctrl+Shift+F8"},
    "capture": {
        "mode": "monitor",
        "browser_bar": 125,
        "window_title_keywords": ["Google Maps", "Google Карты", "Карты Google", "Google Mapy"],
        "save_last_shot": True,
        "masks": [
            {"corner": "top-left", "x": 0, "y": 0, "width": 460, "height": 160},
            {"corner": "bottom-left", "x": 0, "y": 0, "width": 360, "height": 260},
            {"corner": "bottom-right", "x": 0, "y": 0, "width": 120, "height": 340},
            {"corner": "bottom-left", "x": 0, "y": 0, "width": "full", "height": 32},
        ],
    },
    "overlay": {"seconds": 25, "alpha": 0.97},
    "paths": {"data_dir": "data"},
    "providers": {},
    "presets": {},
}


class SettingsError(ValueError):
    pass


@dataclass
class StageSettings:
    provider: str
    model: str
    effort: str | None
    thinking: str = "auto"
    max_tokens: int = 8000
    fast_model: str = ""     # "" = the provider default for the tier (TIER_MODELS)
    strong_model: str = ""


@dataclass
class ProviderProfile:
    name: str
    type: str
    base_url: str = ""
    api_key_env: str = ""
    response_format: str = "json_object"
    max_tokens_param: str = "max_tokens"
    send_effort: bool = False
    fallbacks: bool = False

    def api_key(self) -> str | None:
        return (os.environ.get(self.api_key_env) or None) if self.api_key_env else None


@dataclass
class Mask:
    corner: str
    x: int
    y: int
    width: int | None  # None = full width
    height: int


@dataclass
class CaptureSettings:
    mode: str
    browser_bar: int
    window_title_keywords: list[str]
    masks: list[Mask]
    save_last_shot: bool


@dataclass
class OverlaySettings:
    seconds: float
    alpha: float


@dataclass
class Hotkey:
    text: str
    mods: int
    vk: int


@dataclass
class Settings:
    level: str
    speed: int
    accuracy: int
    point_strategy: str
    eyes: StageSettings
    locate: StageSettings
    hotkeys: dict[str, Hotkey]
    capture: CaptureSettings
    overlay: OverlaySettings
    data_dir: Path
    providers: dict[str, ProviderProfile]
    preset: str = ""
    config_path: Path | None = None
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def plan(self) -> Plan:
        return make_plan(self.level, self.speed, self.accuracy)

    @property
    def use_locate(self) -> bool:
        return self.plan.locate

    def stage_for(self, name: str, tier: str = "base", effort: str | None = None) -> StageSettings:
        """The eyes/locate stage with the model of the given tier (and an effort override)."""
        if tier not in TIERS:
            raise SettingsError(f"unknown tier {tier!r}")
        st: StageSettings = getattr(self, name)
        model = st.model
        if tier != "base":
            own = st.fast_model if tier == "fast" else st.strong_model
            model = own or TIER_MODELS.get(self.provider(st.provider).type, {}).get(tier) or st.model
        return dataclasses.replace(st, model=model, effort=effort or st.effort)

    def provider(self, name: str) -> ProviderProfile:
        try:
            return self.providers[name]
        except KeyError:
            raise SettingsError(f"unknown provider '{name}'; known: {', '.join(sorted(self.providers))}") from None

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


# ---------------------------------------------------------------- hotkeys

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
_MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT, "win": MOD_WIN}
_NAMED_KEYS = {"pause": 0x13, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
               "delete": 0x2E, "scrolllock": 0x91, "space": 0x20, "tab": 0x09}


def parse_hotkey(text: str) -> Hotkey:
    """'F8', 'Ctrl+Shift+F8', 'Alt+G' -> Windows modifier flags + virtual key code."""
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if not parts:
        raise SettingsError(f"empty hotkey: {text!r}")
    mods = 0
    for p in parts[:-1]:
        if p.lower() not in _MODS:
            raise SettingsError(f"unknown modifier '{p}' in hotkey {text!r} (use Ctrl, Shift, Alt, Win)")
        mods |= _MODS[p.lower()]
    key = parts[-1]
    low = key.lower()
    if low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
        vk = 0x70 + int(low[1:]) - 1
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif low in _NAMED_KEYS:
        vk = _NAMED_KEYS[low]
    else:
        raise SettingsError(f"unknown key '{key}' in hotkey {text!r}")
    return Hotkey(text=text, mods=mods, vk=vk)


# ---------------------------------------------------------------- loading

def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=VALUE lines; existing environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key and value:
            os.environ.setdefault(key, value)


def find_config(path: str | Path | None = None) -> Path | None:
    if path:
        p = Path(path)
        if not p.is_file():
            raise SettingsError(f"config file not found: {p}")
        return p
    p = Path.cwd() / "config.toml"
    return p if p.is_file() else None


def _choice(name: str, value, allowed) -> str:
    if value not in allowed:
        raise SettingsError(f"{name} must be one of {', '.join(allowed)}; got {value!r}")
    return value


def _scale(name: str, value) -> int:
    try:
        return scale_value(name, value)
    except ValueError as e:
        raise SettingsError(str(e)) from None


def _stage(name: str, d: dict) -> StageSettings:
    effort = d.get("effort") or None
    return StageSettings(
        provider=str(d["provider"]),
        model=str(d["model"]),
        effort=effort,
        thinking=_choice(f"{name}.thinking", d.get("thinking", "auto"), THINKING),
        max_tokens=int(d.get("max_tokens", 8000)),
        fast_model=str(d.get("fast_model") or ""),
        strong_model=str(d.get("strong_model") or ""),
    )


def _providers(user: dict) -> dict[str, ProviderProfile]:
    merged = deep_merge(BUILTIN_PROVIDERS, user)
    out = {}
    for name, d in merged.items():
        if "type" not in d:
            raise SettingsError(f"[providers.{name}] needs a type: {', '.join(PROVIDER_TYPES)}")
        _choice(f"providers.{name}.type", d["type"], PROVIDER_TYPES)
        if "response_format" in d:
            _choice(f"providers.{name}.response_format", d["response_format"], RESPONSE_FORMATS)
        known = ProviderProfile.__dataclass_fields__.keys() - {"name"}
        unknown = set(d) - known
        if unknown:
            raise SettingsError(f"[providers.{name}] unknown keys: {', '.join(sorted(unknown))}")
        out[name] = ProviderProfile(name=name, **d)
    return out


def _masks(items: list[dict]) -> list[Mask]:
    out = []
    for m in items:
        corner = _choice("capture.masks.corner", m["corner"],
                         ("top-left", "top-right", "bottom-left", "bottom-right"))
        width = m.get("width", "full")
        out.append(Mask(corner, int(m.get("x", 0)), int(m.get("y", 0)),
                        None if width == "full" else int(width), int(m["height"])))
    return out


def apply_preset(data: dict, name: str) -> dict:
    """A preset is a [presets.<name>] table that overrides any of the top-level settings."""
    if not name:
        return data
    presets = data.get("presets", {})
    if name not in presets:
        raise SettingsError(f"unknown preset '{name}'; defined: {', '.join(sorted(presets)) or 'none'}")
    return deep_merge(data, presets[name])


def build_settings(data: dict, base_dir: Path, config_path: Path | None = None) -> Settings:
    """data: defaults merged with config.toml, the preset and overrides already applied."""
    preset = data.get("preset") or ""
    providers = _providers(data.get("providers", {}))
    s = Settings(
        level=_choice("level", data["level"], LEVELS),
        speed=_scale("speed", data["speed"]),
        accuracy=_scale("accuracy", data["accuracy"]),
        point_strategy=_choice("point_strategy", data["point_strategy"], POINT_STRATEGIES),
        eyes=_stage("eyes", data["eyes"]),
        locate=_stage("locate", data["locate"]),
        hotkeys={k: parse_hotkey(v) for k, v in data["hotkeys"].items()},
        capture=CaptureSettings(
            mode=_choice("capture.mode", data["capture"]["mode"], ("monitor", "window")),
            browser_bar=int(data["capture"]["browser_bar"]),
            window_title_keywords=list(data["capture"]["window_title_keywords"]),
            masks=_masks(data["capture"]["masks"]),
            save_last_shot=bool(data["capture"]["save_last_shot"]),
        ),
        overlay=OverlaySettings(seconds=float(data["overlay"]["seconds"]), alpha=float(data["overlay"]["alpha"])),
        data_dir=(base_dir / data["paths"]["data_dir"]).resolve(),
        providers=providers,
        preset=preset,
        config_path=config_path,
        raw=data,
    )
    for stage in (s.eyes, s.locate):
        s.provider(stage.provider)  # fail early on a typo
    return s


def load_settings(path: str | Path | None = None, overrides: dict | None = None) -> Settings:
    """Reads config.toml (if any) and .env, applies command-line overrides, validates."""
    cfg = find_config(path)
    base_dir = cfg.parent if cfg else Path.cwd()
    load_dotenv(base_dir / ".env")
    data = DEFAULTS
    if cfg:
        with cfg.open("rb") as f:
            try:
                data = deep_merge(DEFAULTS, tomllib.load(f))
            except tomllib.TOMLDecodeError as e:
                raise SettingsError(f"{cfg}: {e}") from None
    overrides = dict(overrides or {})
    preset = overrides.pop("preset", None) or data.get("preset") or ""
    data = apply_preset(data, preset)  # the preset first, so command-line flags win over it
    data = deep_merge(data, overrides)
    data["preset"] = preset
    return build_settings(data, base_dir, cfg)


# ---------------------------------------------------------------- saving slider choices

_TOP_KEY = r"^{key}\s*=.*$"


def save_choices(path: Path, values: dict) -> None:
    """Writes top-level keys (level, speed, accuracy) into config.toml, keeping everything else.

    An existing `key = ...` line before the first [table] is replaced; a missing key is added
    above the first table. Comments and formatting elsewhere stay as they are.
    """
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    first_table = re.search(r"^\s*\[", text, re.M)
    head, tail = (text[:first_table.start()], text[first_table.start():]) if first_table else (text, "")
    for key, value in values.items():
        line = f'{key} = "{value}"' if isinstance(value, str) else f"{key} = {value}"
        pattern = re.compile(_TOP_KEY.format(key=re.escape(key)), re.M)
        if pattern.search(head):
            head = pattern.sub(lambda _m: line, head, count=1)
        else:
            head = head.rstrip("\n") + ("\n" if head.strip() else "") + line + "\n\n"
    path.write_text(head + tail, encoding="utf-8")
