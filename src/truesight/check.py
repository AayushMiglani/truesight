import argparse
import asyncio
import os
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from truesight.cli import fail
from truesight.config import require_config
from truesight.connectors import Connector, read_connectors, resolve_secrets
from truesight.model import describe_model, model_from_env
from truesight.settings import ConfigError
from truesight.tools import connect

DEFAULT_TIMEOUT_SECONDS = 120.0


class Status(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class Row:
    name: str
    status: Status
    detail: str


def main(argv: Sequence[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        path = require_config(args.config)
        connectors = read_connectors(path)
    except ConfigError as exc:
        _print([_model_row()])
        return fail(2, str(exc))
    print(f"config: {path}")
    rows = [_model_row(), *asyncio.run(_check_all(connectors, args.timeout))]
    _print(rows)
    return 1 if any(row.status is Status.FAIL for row in rows) else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="truesight check",
        description="Check the model settings and start each connector to confirm its tools.",
    )
    parser.add_argument("--config", "--connectors", dest="config", metavar="PATH", type=Path)
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="seconds to wait for each connector (default %(default)s)",
    )
    return parser


def _model_row() -> Row:
    try:
        model = model_from_env()
    except ConfigError as exc:
        return Row("model", Status.FAIL, str(exc))
    return Row("model", Status.OK, f"{describe_model(model)} (settings only; no request sent)")


async def _check_all(connectors: Sequence[Connector], wait_seconds: float) -> list[Row]:
    return [await _check(connector, wait_seconds) for connector in connectors]


async def _check(connector: Connector, wait_seconds: float) -> Row:
    try:
        resolved = resolve_secrets(connector, os.environ)
    except ConfigError as exc:
        return Row(connector.name, Status.FAIL, str(exc))
    server = connect(resolved).server
    try:
        async with asyncio.timeout(wait_seconds), server:
            offered = {tool.name for tool in await server.list_tools()}
    except TimeoutError:
        return Row(connector.name, Status.FAIL, f"no answer within {wait_seconds:g}s")
    except Exception as exc:
        return Row(connector.name, Status.FAIL, f"cannot connect: {_reason(exc)}")
    return _tools_row(connector, offered)


def _tools_row(connector: Connector, offered: set[str]) -> Row:
    allowed = connector.tools
    missing = [name for name in allowed if name not in offered]
    found = f"{len(allowed) - len(missing)}/{len(allowed)} allowed tools offered"
    if len(missing) == len(allowed):
        return Row(connector.name, Status.FAIL, f"{found}; server offers {_list(offered)}")
    if missing:
        return Row(connector.name, Status.WARN, f"{found}; missing {', '.join(missing)}")
    return Row(connector.name, Status.OK, found)


def _reason(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        return _reason(exc.exceptions[0])
    return str(exc) or type(exc).__name__


def _list(names: set[str]) -> str:
    return ", ".join(sorted(names)) or "no tools"


def _print(rows: Sequence[Row]) -> None:
    width = max(len(row.name) for row in rows)
    for row in rows:
        print(f"{row.name:<{width}}  {row.status.value:<4}  {row.detail}")
