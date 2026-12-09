import sys
from pathlib import Path

from truesight.trigger import InputError

MAX_CONTEXT_CHARS = 100_000


def read_context(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read --context-file {path}: {exc}") from exc
    if len(text) > MAX_CONTEXT_CHARS:
        raise InputError(
            f"--context-file {path} is {len(text)} characters; the limit is {MAX_CONTEXT_CHARS}"
        )
    return text


def fail(code: int, message: str) -> int:
    print(f"truesight: {message}", file=sys.stderr)
    return code
