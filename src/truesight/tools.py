import json
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastmcp.client.transports import StdioTransport
from pydantic_ai import AbstractToolset, FunctionToolset, RunContext
from pydantic_ai.mcp import CallToolFunc, MCPToolset, ToolResult

from truesight.connectors import Connector

logger = logging.getLogger(__name__)

MAX_RESULT_CHARS = 30_000

Toolsets = list[AbstractToolset[None]]


class ConnectorError(Exception):
    pass


def echo(text: str) -> str:
    """Return the given text unchanged."""
    return text


echo_toolset = FunctionToolset([echo])


@dataclass(frozen=True)
class Connected:
    connector: Connector
    server: MCPToolset[None]
    toolset: AbstractToolset[None]


def connect(connector: Connector) -> Connected:
    server = _server(connector)
    allowed = frozenset(connector.tools)
    toolset = server.filtered(lambda _ctx, tool: tool.name in allowed).prefixed(connector.name)
    return Connected(connector=connector, server=server, toolset=toolset)


def url_toolsets(mcp_urls: Sequence[str]) -> Toolsets:
    if not mcp_urls:
        return [echo_toolset]
    servers = [
        MCPToolset(url, tool_error_behavior="failed", process_tool_call=cap_result)
        for url in mcp_urls
    ]
    if len(servers) == 1:
        return list(servers)
    return [server.prefixed(f"mcp{i}") for i, server in enumerate(servers, start=1)]


@asynccontextmanager
async def open_connectors(connected: Sequence[Connected]) -> AsyncIterator[None]:
    async with AsyncExitStack() as stack:
        for item in connected:
            await _enter(stack, item)
        await _check_allowlists(connected)
        yield


async def _enter(stack: AsyncExitStack, item: Connected) -> None:
    try:
        await stack.enter_async_context(item.server)
    except Exception as exc:
        raise ConnectorError(f"connector {item.connector.name}: cannot connect: {exc}") from exc


async def _check_allowlists(connected: Sequence[Connected]) -> None:
    for item in connected:
        offered = {tool.name for tool in await item.server.list_tools()}
        allowed = item.connector.tools
        missing = [name for name in allowed if name not in offered]
        if len(missing) == len(allowed):
            raise ConnectorError(
                f"connector {item.connector.name}: none of its allowed tools are offered by the "
                f"server; it offers {', '.join(sorted(offered)) or 'no tools'}"
            )
        if missing:
            logger.warning(
                "connector %s: allowed tools not offered by the server: %s",
                item.connector.name,
                ", ".join(missing),
            )


def _server(connector: Connector) -> MCPToolset[None]:
    if connector.command is not None:
        transport = StdioTransport(
            connector.command, list(connector.args), env=dict(connector.env) or None
        )
        return MCPToolset(
            transport, id=connector.name, tool_error_behavior="failed", process_tool_call=cap_result
        )
    return MCPToolset(
        str(connector.url),
        id=connector.name,
        tool_error_behavior="failed",
        process_tool_call=cap_result,
        headers=dict(connector.headers) or None,
    )


async def cap_result(
    _ctx: RunContext[Any], call_tool: CallToolFunc, name: str, args: dict[str, Any]
) -> ToolResult:
    return truncate(await call_tool(name, args))


def truncate(result: ToolResult) -> ToolResult:
    if isinstance(result, str):
        text = result
    elif isinstance(result, dict | list):
        text = json.dumps(result, ensure_ascii=False, default=str)
    else:
        return result
    if len(text) <= MAX_RESULT_CHARS:
        return result
    return (
        f"{text[:MAX_RESULT_CHARS]}\n[truncated: the result has {len(text)} characters; "
        f"this is the first {MAX_RESULT_CHARS}. Narrow the query to see the rest.]"
    )
