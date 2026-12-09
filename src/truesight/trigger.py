import re
from collections.abc import Sequence
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, HttpUrl, model_validator
from pydantic_ai import ModelMessage, ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.exceptions import ModelRetry, ToolFailed

from truesight.settings import ConfigError
from truesight.tools import Connected, ConnectorError, truncate

SENTRY = "sentry"
DETAILS_TOOL = "get_issue_details"
BREADCRUMBS_TOOL = "get_issue_breadcrumbs"
TAGS_TOOL = "get_issue_tag_values"
PREFETCH_TAGS = ("release", "environment")
SHORT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,98}-[A-Za-z0-9]{1,20}$|^\d{1,20}$")
ORG_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
PREFETCH_ID = "prefetch"
MAX_ALERT_CHARS = 4_000


class InputError(Exception):
    pass


class SentryIssue(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    issue_id: str | None = None
    issue_url: HttpUrl | None = None
    organization: str | None = None

    @model_validator(mode="after")
    def _one_reference(self) -> Self:
        if (self.issue_id is None) == (self.issue_url is None):
            raise ValueError("set exactly one of issue_id or issue_url")
        return self

    @property
    def label(self) -> str:
        return self.issue_id or str(self.issue_url)

    def reference_args(self) -> dict[str, str]:
        args = {"issueUrl": str(self.issue_url)} if self.issue_url else {"issueId": self.label}
        if self.organization:
            args["organizationSlug"] = self.organization
        return args


def parse_sentry_issue(ref: str, organization: str | None = None) -> SentryIssue:
    ref = ref.strip()
    if organization is not None and not ORG_SLUG.match(organization):
        raise ConfigError(f"not a Sentry organization slug: {organization!r}")
    if ref.startswith(("http://", "https://")):
        if len(ref) > 2_000:
            raise ConfigError("Sentry issue URL is longer than 2000 characters")
        return SentryIssue(issue_url=HttpUrl(ref), organization=organization)
    if not SHORT_ID.match(ref):
        raise ConfigError(f"not a Sentry issue short ID, numeric ID or URL: {ref!r}")
    return SentryIssue(issue_id=ref, organization=organization)


def build_trigger(
    alert: str = "", sentry_issue: str | None = None, sentry_org: str | None = None
) -> str | SentryIssue:
    alert = alert.strip()
    if sentry_issue is None:
        if sentry_org is not None:
            raise InputError("sentry_org applies only with sentry_issue")
        if not alert:
            raise InputError("give an alert or a Sentry issue")
        if len(alert) > MAX_ALERT_CHARS:
            raise InputError(f"alert is {len(alert)} characters; the limit is {MAX_ALERT_CHARS}")
        return alert
    if alert:
        raise InputError("give an alert or a Sentry issue, not both")
    return parse_sentry_issue(sentry_issue, sentry_org)


def opening_prompt(issue: SentryIssue) -> str:
    return (
        f"Sentry issue {issue.label} fired. Find the fault that caused it. The issue and its "
        "latest event were fetched for you below."
    )


def sentry_connector(connected: Sequence[Connected]) -> Connected:
    for item in connected:
        if item.connector.name == SENTRY:
            if DETAILS_TOOL not in item.connector.tools:
                raise ConfigError(f"connector {SENTRY}: allow {DETAILS_TOOL} to use --sentry-issue")
            return item
    raise ConfigError(f"--sentry-issue needs a connector named {SENTRY!r}")


async def prefetch(issue: SentryIssue, sentry: Connected) -> list[ModelMessage]:
    calls = _prefetch_calls(issue, sentry.connector.tools)
    details = await _call(sentry, 0, *calls[0])
    if details.outcome != "success":
        raise ConnectorError(f"cannot fetch Sentry issue {issue.label}: {details.content}")
    rest = [await _call(sentry, i, name, args) for i, (name, args) in enumerate(calls) if i > 0]
    returns = [details, *rest]
    call_parts = [
        ToolCallPart(_prefixed(name), args, tool_call_id=_call_id(i))
        for i, (name, args) in enumerate(calls)
    ]
    return [
        ModelRequest.user_text_prompt(opening_prompt(issue)),
        ModelResponse(parts=call_parts, model_name=PREFETCH_ID),
        ModelRequest(parts=returns),
    ]


def _prefetch_calls(issue: SentryIssue, allowed: Sequence[str]) -> list[tuple[str, dict[str, Any]]]:
    ref = issue.reference_args()
    calls: list[tuple[str, dict[str, Any]]] = [(DETAILS_TOOL, ref)]
    if BREADCRUMBS_TOOL in allowed:
        calls.append((BREADCRUMBS_TOOL, ref))
    if TAGS_TOOL in allowed:
        calls.extend((TAGS_TOOL, {**ref, "tagKey": tag}) for tag in PREFETCH_TAGS)
    return calls


async def _call(sentry: Connected, index: int, name: str, args: dict[str, Any]) -> ToolReturnPart:
    outcome: Literal["success", "failed"] = "success"
    try:
        content = truncate(await sentry.server.direct_call_tool(name, args))
    except (ToolFailed, ModelRetry) as exc:
        content = str(exc)
        outcome = "failed"
    return ToolReturnPart(
        tool_name=_prefixed(name), content=content, tool_call_id=_call_id(index), outcome=outcome
    )


def _prefixed(name: str) -> str:
    return f"{SENTRY}_{name}"


def _call_id(index: int) -> str:
    return f"{PREFETCH_ID}-{index}"
