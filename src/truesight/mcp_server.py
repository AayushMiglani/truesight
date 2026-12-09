import argparse
from collections.abc import Sequence
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic_ai import AgentRunError

from truesight.agent import MaxStepsExceeded, investigate_async
from truesight.answer import Answer
from truesight.cli import fail, read_context
from truesight.config import load_config
from truesight.connectors import Connector
from truesight.settings import ConfigError
from truesight.telemetry import configure_sentry
from truesight.tools import ConnectorError
from truesight.trigger import InputError, build_trigger
from truesight.version import __version__

INSTRUCTIONS = (
    "truesight investigates a production incident with read-only access to the systems it is "
    "connected to, and returns the root cause with the evidence for it. An investigation takes "
    "minutes and many model requests: call investigate once per incident."
)
TOOL_DESCRIPTION = (
    "Investigate a production incident and return its likely root cause as JSON: status "
    "(established or not_established), summary, component, fault_type, location, mechanism, "
    "evidence and ruled_out. Give either alert (the alert text or a description of the symptom) "
    "or sentry_issue (a Sentry short ID, numeric ID or URL; needs a sentry connector)."
)


def main(argv: Sequence[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        connectors = load_config(args.config)
        context = read_context(args.context_file)
        configure_sentry()
    except (ConfigError, InputError) as exc:
        return fail(2, str(exc))
    build_server(connectors, context).run("stdio")
    return 0


def build_server(connectors: Sequence[Connector], context: str | None = None) -> MCPServer:
    server = MCPServer("truesight", instructions=INSTRUCTIONS, version=__version__)

    @server.tool(
        name="investigate",
        description=TOOL_DESCRIPTION,
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    async def investigate(
        alert: str = "",
        sentry_issue: str | None = None,
        sentry_org: str | None = None,
        extra_context: str | None = None,
    ) -> Answer:
        try:
            trigger = build_trigger(alert, sentry_issue, sentry_org)
            return await investigate_async(
                trigger, connectors=connectors, context=_join(context, extra_context)
            )
        except (InputError, ConfigError, ConnectorError) as exc:
            raise ToolError(str(exc)) from exc
        except (AgentRunError, MaxStepsExceeded) as exc:
            raise ToolError(f"investigation failed: {exc}") from exc

    return server


def _join(*parts: str | None) -> str | None:
    present = [part for part in parts if part]
    return "\n\n".join(present) or None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="truesight mcp",
        description="Serve truesight over MCP (stdio) as an `investigate` tool.",
    )
    parser.add_argument("--config", "--connectors", dest="config", metavar="PATH", type=Path)
    parser.add_argument("--context-file", metavar="PATH", type=Path)
    return parser
