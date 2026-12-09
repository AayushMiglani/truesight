import os
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator

from truesight.presets import apply_preset
from truesight.settings import ConfigError

NAME_PATTERN = r"^[a-z][a-z0-9]*$"
SECRET_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


class Connector(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=NAME_PATTERN, max_length=20)
    description: str = Field(min_length=1, max_length=500)
    command: str | None = Field(default=None, min_length=1)
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = Field(default_factory=dict)
    url: HttpUrl | None = None
    headers: Mapping[str, str] = Field(default_factory=dict)
    tools: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_transport(self) -> Self:
        if (self.command is None) == (self.url is None):
            raise ValueError("set exactly one of command (stdio) or url (Streamable HTTP)")
        if self.command is None and (self.args or self.env):
            raise ValueError("args and env apply only to a command connector")
        if self.url is None and self.headers:
            raise ValueError("headers apply only to a url connector")
        return self


class ConnectorsFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    connector: tuple[Connector, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_names(self) -> Self:
        names = [c.name for c in self.connector]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"duplicate connector names: {', '.join(duplicates)}")
        return self


def load_connectors(path: Path, environ: Mapping[str, str] | None = None) -> tuple[Connector, ...]:
    source = os.environ if environ is None else environ
    return tuple(resolve_secrets(c, source) for c in read_connectors(path))


def read_connectors(path: Path) -> tuple[Connector, ...]:
    raw = _read_toml(path)
    try:
        parsed = ConnectorsFile.model_validate(_with_presets(raw))
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}" for error in exc.errors()
        )
        raise ConfigError(f"invalid config file {path}: {problems}") from exc
    except ConfigError as exc:
        raise ConfigError(f"invalid config file {path}: {exc}") from exc
    return parsed.connector


def resolve_secrets(connector: Connector, environ: Mapping[str, str]) -> Connector:
    return connector.model_copy(
        update={
            "env": _expand(connector.name, "env", connector.env, environ),
            "headers": _expand(connector.name, "headers", connector.headers, environ),
        }
    )


def required_variables(connector: Connector) -> tuple[str, ...]:
    values = [*connector.env.values(), *connector.headers.values()]
    names = {
        match.group(1)
        for value in values
        for match in SECRET_REF.finditer(value)
        if match.group(2) is None
    }
    return tuple(sorted(names))


def describe(connectors: tuple[Connector, ...]) -> str:
    lines = [f"- {c.name}: {c.description}" for c in connectors]
    return "\n".join(lines)


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc


def _with_presets(raw: Mapping[str, Any]) -> dict[str, Any]:
    entries = raw.get("connector")
    if not isinstance(entries, list):
        return dict(raw)
    expanded = [apply_preset(e) if isinstance(e, Mapping) else e for e in entries]
    return {**raw, "connector": expanded}


def _expand(
    name: str, field: str, values: Mapping[str, str], environ: Mapping[str, str]
) -> dict[str, str]:
    expanded = {
        key: _expand_value(name, field, key, value, environ) for key, value in values.items()
    }
    return {key: value for key, value in expanded.items() if value}


def _expand_value(name: str, field: str, key: str, value: str, environ: Mapping[str, str]) -> str:
    missing = {
        match.group(1)
        for match in SECRET_REF.finditer(value)
        if match.group(2) is None and not environ.get(match.group(1))
    }
    if missing:
        raise ConfigError(
            f"connector {name}: {field}.{key} needs environment variable "
            f"{', '.join(sorted(missing))}, which is not set"
        )
    return SECRET_REF.sub(lambda m: environ.get(m.group(1)) or m.group(2) or "", value)
