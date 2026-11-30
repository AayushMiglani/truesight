import os
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator

from truesight.settings import ConfigError

NAME_PATTERN = r"^[a-z][a-z0-9]*$"
SECRET_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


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
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read connectors file {path}: {exc}") from exc
    try:
        parsed = ConnectorsFile.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}" for error in exc.errors()
        )
        raise ConfigError(f"invalid connectors file {path}: {problems}") from exc
    source = os.environ if environ is None else environ
    return tuple(_resolve_secrets(c, source) for c in parsed.connector)


def _resolve_secrets(connector: Connector, environ: Mapping[str, str]) -> Connector:
    return connector.model_copy(
        update={
            "env": _expand(connector.name, "env", connector.env, environ),
            "headers": _expand(connector.name, "headers", connector.headers, environ),
        }
    )


def _expand(
    name: str, field: str, values: Mapping[str, str], environ: Mapping[str, str]
) -> dict[str, str]:
    return {key: _expand_value(name, field, key, value, environ) for key, value in values.items()}


def _expand_value(name: str, field: str, key: str, value: str, environ: Mapping[str, str]) -> str:
    missing = [ref for ref in SECRET_REF.findall(value) if not environ.get(ref)]
    if missing:
        raise ConfigError(
            f"connector {name}: {field}.{key} needs environment variable "
            f"{', '.join(sorted(set(missing)))}, which is not set"
        )
    return SECRET_REF.sub(lambda m: environ[m.group(1)], value)


def describe(connectors: tuple[Connector, ...]) -> str:
    lines = [f"- {c.name}: {c.description}" for c in connectors]
    return "\n".join(lines)
