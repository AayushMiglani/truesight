import tomllib
from collections.abc import Mapping
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from truesight.settings import ConfigError

PRESET_DIR_PLACEHOLDER = "{preset_dir}"
TRANSPORT_FIELDS = ("command", "args", "env", "url", "headers")


def preset_dir() -> Path:
    return Path(str(files("truesight").joinpath("presets")))


@cache
def presets() -> Mapping[str, Mapping[str, Any]]:
    text = (preset_dir() / "presets.toml").read_text(encoding="utf-8")
    return tomllib.loads(text)


def preset_names() -> tuple[str, ...]:
    return tuple(presets())


def preset(name: str) -> dict[str, Any]:
    found = presets().get(name)
    if found is None:
        raise ConfigError(f"unknown preset {name!r}; available: {', '.join(preset_names())}")
    args = [arg.replace(PRESET_DIR_PLACEHOLDER, str(preset_dir())) for arg in found.get("args", ())]
    return {"name": name, **found, **({"args": args} if args else {})}


def apply_preset(entry: Mapping[str, Any]) -> dict[str, Any]:
    name = entry.get("preset")
    if name is None:
        return dict(entry)
    if not isinstance(name, str):
        raise ConfigError(f"preset must be a string, got {name!r}")
    base = preset(name)
    overrides = {key: value for key, value in entry.items() if key != "preset"}
    if "command" in overrides or "url" in overrides:
        base = {key: value for key, value in base.items() if key not in TRANSPORT_FIELDS}
    return {**base, **overrides}
