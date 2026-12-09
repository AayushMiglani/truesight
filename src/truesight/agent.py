import asyncio
from collections.abc import Sequence
from pathlib import Path

import pydantic_ai
from pydantic_ai import (
    Agent,
    AgentRunResult,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ModelRetry,
    ModelSettings,
    RunContext,
    ToolCallPart,
    ToolOutput,
    ToolReturnPart,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UsageLimits,
    capture_run_messages,
)
from pydantic_ai.models import Model

from truesight.answer import Answer, answer_error
from truesight.connectors import Connector, describe
from truesight.model import default_model_settings, model_from_env, model_from_name
from truesight.prompts import (
    OUT_OF_STEPS,
    SUBMIT_ALONE,
    SUBMIT_ANSWER,
    SUBMIT_DESCRIPTION,
    SYSTEM_PROMPT,
    instructions,
)
from truesight.tools import Connected, Toolsets, connect, open_connectors, url_toolsets
from truesight.trigger import SentryIssue, prefetch, sentry_connector

pydantic_ai.BANNER_ENABLED = False

DEFAULT_MAX_STEPS = 20
TOOL_CALLS_PER_STEP = 4
MAX_TOTAL_TOKENS = 2_000_000


class MaxStepsExceeded(Exception):
    pass


Trigger = str | SentryIssue


def investigate(
    alert: Trigger,
    model: Model | str | None = None,
    mcp_urls: Sequence[str] = (),
    connectors: Sequence[Connector] = (),
    max_steps: int = DEFAULT_MAX_STEPS,
    context: str | None = None,
    trace: Path | None = None,
    prompt: str | None = None,
) -> Answer:
    return asyncio.run(
        investigate_async(
            alert,
            model=model,
            mcp_urls=mcp_urls,
            connectors=connectors,
            max_steps=max_steps,
            context=context,
            trace=trace,
            prompt=prompt,
        )
    )


async def investigate_async(
    alert: Trigger,
    *,
    model: Model | str | None = None,
    mcp_urls: Sequence[str] = (),
    connectors: Sequence[Connector] = (),
    max_steps: int = DEFAULT_MAX_STEPS,
    context: str | None = None,
    trace: Path | None = None,
    prompt: str | None = None,
) -> Answer:
    if mcp_urls and connectors:
        raise ValueError("pass mcp_urls or connectors, not both")
    model = _resolve_model(model)
    settings = _model_settings(model)
    connected = [connect(c) for c in connectors]
    sentry = sentry_connector(connected) if isinstance(alert, SentryIssue) else None
    toolsets = [c.toolset for c in connected] if connected else url_toolsets(mcp_urls)
    text = instructions(prompt or SYSTEM_PROMPT, context, _connectors_text(connected))
    agent = _agent(model, settings, toolsets, text, max_steps, final=False)
    async with open_connectors(connected), agent:
        history = await prefetch(alert, sentry) if isinstance(alert, SentryIssue) and sentry else []
        with capture_run_messages() as messages:
            try:
                result = await agent.run(
                    None if history else str(alert),
                    message_history=history or None,
                    usage_limits=_usage_limits(max_steps),
                )
            except UsageLimitExceeded:
                result = await _final_turn(model, settings, messages, text, max_steps, trace)
            except Exception:
                _write_trace(trace, messages)
                raise
    _write_trace(trace, result.all_messages())
    return result.output


def _usage_limits(max_steps: int) -> UsageLimits:
    return UsageLimits(
        request_limit=max_steps,
        tool_calls_limit=max_steps * TOOL_CALLS_PER_STEP,
        total_tokens_limit=MAX_TOTAL_TOKENS,
    )


def _resolve_model(model: Model | str | None) -> Model:
    if model is None:
        return model_from_env()
    if isinstance(model, str):
        return model_from_name(model)
    return model


def _model_settings(model: Model) -> ModelSettings:
    return model.settings or default_model_settings()


async def _final_turn(
    model: Model,
    settings: ModelSettings,
    messages: list[ModelMessage],
    text: str,
    max_steps: int,
    trace: Path | None,
) -> AgentRunResult[Answer]:
    agent = _agent(model, settings, [], text, max_steps, final=True)
    with capture_run_messages() as captured:
        try:
            return await agent.run(
                OUT_OF_STEPS,
                message_history=list(messages),
                usage_limits=UsageLimits(request_limit=1),
            )
        except (UsageLimitExceeded, UnexpectedModelBehavior) as exc:
            _write_trace(trace, captured)
            raise MaxStepsExceeded(f"no final answer after {max_steps} steps ({exc})") from exc
        except Exception:
            _write_trace(trace, captured)
            raise


def _write_trace(trace: Path | None, messages: Sequence[ModelMessage]) -> None:
    if trace is not None:
        trace.write_bytes(ModelMessagesTypeAdapter.dump_json(list(messages)))


def _connectors_text(connected: Sequence[Connected]) -> str | None:
    if not connected:
        return None
    return describe(tuple(c.connector for c in connected))


def _agent(
    model: Model,
    settings: ModelSettings,
    toolsets: Toolsets,
    text: str,
    max_steps: int,
    final: bool,
) -> Agent[None, Answer]:
    agent = Agent(
        model,
        deps_type=type(None),
        name="truesight",
        output_type=ToolOutput(Answer, name=SUBMIT_ANSWER, description=SUBMIT_DESCRIPTION),
        instructions=text,
        toolsets=toolsets,
        retries=max_steps,
        model_settings=settings,
    )

    @agent.output_validator
    def check(ctx: RunContext[None], answer: Answer) -> Answer:
        if not final and _has_other_calls(ctx.messages):
            raise ModelRetry(SUBMIT_ALONE)
        error = answer_error(answer, _called_tools(ctx.messages))
        if error is None:
            return answer
        if not final:
            raise ModelRetry(error)
        summary = f"{answer.summary} (unchecked: {error})"
        return answer.model_copy(update={"status": "not_established", "summary": summary})

    return agent


def _has_other_calls(messages: Sequence[ModelMessage]) -> bool:
    last = messages[-1]
    return isinstance(last, ModelResponse) and any(
        isinstance(part, ToolCallPart) and part.tool_name != SUBMIT_ANSWER for part in last.parts
    )


def _called_tools(messages: Sequence[ModelMessage]) -> set[str]:
    return {
        part.tool_name
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
        and part.outcome in ("success", "failed")
        and part.tool_name != SUBMIT_ANSWER
    }
