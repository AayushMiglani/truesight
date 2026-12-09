import argparse
import json
import sys
from collections.abc import Callable, Sequence
from enum import IntEnum
from pathlib import Path
from urllib.parse import urlparse

from pydantic_ai import AgentRunError

from truesight import check, init_command, mcp_server
from truesight.agent import MaxStepsExceeded, investigate
from truesight.cli import fail, read_context
from truesight.config import load_config, load_env_file
from truesight.settings import ConfigError
from truesight.telemetry import configure_sentry
from truesight.tools import ConnectorError
from truesight.trigger import InputError, build_trigger
from truesight.version import __version__

USAGE = (
    "truesight [--config PATH | --mcp-url URL...] [--context-file PATH] "
    "[--trace PATH] (ALERT | --sentry-issue REF [--sentry-org SLUG])\n"
    "       truesight {init,check,mcp} [--help]"
)
COMMANDS: dict[str, Callable[[Sequence[str]], int]] = {
    "init": init_command.main,
    "check": check.main,
    "mcp": mcp_server.main,
}


class Exit(IntEnum):
    ESTABLISHED = 0
    FAILED = 1
    USAGE = 2
    NOT_ESTABLISHED = 3


def entrypoint() -> None:
    load_env_file()
    raise SystemExit(main())


def main(argv: list[str] | None = None) -> int:
    args = (sys.argv if argv is None else argv)[1:]
    if args and args[0] in COMMANDS:
        return COMMANDS[args[0]](args[1:])
    return _investigate(args)


def _investigate(argv: Sequence[str]) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    alert = " ".join(args.alert).strip()
    if not alert and args.sentry_issue is None:
        parser.print_usage()
        return Exit.ESTABLISHED
    try:
        trigger = build_trigger(alert, args.sentry_issue, args.sentry_org)
        context = read_context(args.context_file)
        connectors = () if args.mcp_url else load_config(args.config)
        configure_sentry()
        answer = investigate(
            trigger,
            mcp_urls=args.mcp_url,
            connectors=connectors,
            context=context,
            trace=args.trace,
        )
    except (InputError, ConfigError) as exc:
        return fail(Exit.USAGE, str(exc))
    except ConnectorError as exc:
        return fail(Exit.FAILED, str(exc))
    except (AgentRunError, MaxStepsExceeded) as exc:
        return fail(Exit.FAILED, f"investigation failed: {exc}")
    print(json.dumps(answer.model_dump(), indent=2))
    return Exit.ESTABLISHED if answer.status == "established" else Exit.NOT_ESTABLISHED


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="truesight", usage=USAGE)
    parser.add_argument("--version", action="version", version=f"truesight {__version__}")
    servers = parser.add_mutually_exclusive_group()
    servers.add_argument("--config", "--connectors", dest="config", metavar="PATH", type=Path)
    servers.add_argument("--mcp-url", metavar="URL", action="append", default=[], type=_mcp_url)
    parser.add_argument("--context-file", metavar="PATH", type=Path)
    parser.add_argument("--trace", metavar="PATH", type=Path)
    parser.add_argument("--sentry-issue", metavar="REF")
    parser.add_argument("--sentry-org", metavar="SLUG")
    parser.add_argument("alert", nargs="*")
    return parser


def _mcp_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise argparse.ArgumentTypeError(f"not an http(s) URL: {value!r}")
    return value


if __name__ == "__main__":
    entrypoint()
