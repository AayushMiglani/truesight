import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import load_dotenv

from truesight.connectors import Connector, load_connectors
from truesight.settings import ConfigError

CONFIG_NAME = "truesight.toml"
CONFIG_ENV = "TRUESIGHT_CONFIG"
ENV_FILE = ".env"


def user_config_path(environ: Mapping[str, str] | None = None) -> Path:
    source = os.environ if environ is None else environ
    base = source.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "truesight" / CONFIG_NAME


def find_config(
    explicit: Path | None = None,
    cwd: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    if explicit is not None:
        return explicit
    source = os.environ if environ is None else environ
    from_env = source.get(CONFIG_ENV)
    if from_env:
        return Path(from_env).expanduser()
    local = (cwd or Path.cwd()) / CONFIG_NAME
    candidates = (local, user_config_path(source))
    return next((path for path in candidates if path.is_file()), None)


def require_config(explicit: Path | None = None) -> Path:
    path = find_config(explicit)
    if path is None:
        raise ConfigError(
            f"no {CONFIG_NAME} found in this directory or at {user_config_path()}; "
            "run `truesight init` to create one, or pass --config PATH"
        )
    return path


def load_config(explicit: Path | None = None) -> tuple[Connector, ...]:
    return load_connectors(require_config(explicit))


def load_env_file(path: Path | None = None) -> bool:
    target = path or Path.cwd() / ENV_FILE
    if not target.is_file():
        return False
    return load_dotenv(target, override=False)
