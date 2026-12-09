import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from truesight.cli import fail
from truesight.config import CONFIG_NAME, user_config_path
from truesight.connectors import Connector, required_variables
from truesight.presets import apply_preset, preset_names, presets
from truesight.settings import MODEL_EXAMPLE

HEADER = """\
# truesight configuration: the systems truesight may read from.
# Secrets stay in environment variables: ${VAR} is read at startup (${VAR:-} if optional).
# A field set next to `preset` overrides it: name, description, command, args, env, url,
# headers, tools. Run `truesight check` after editing.
"""


def main(argv: Sequence[str]) -> int:
    args = _parser().parse_args(argv)
    path = user_config_path() if args.user else args.path
    if path.exists() and not args.force:
        return fail(2, f"{path} already exists; pass --force to overwrite it")
    chosen = tuple(args.preset) if args.preset else _ask()
    if not chosen:
        return fail(2, "no systems chosen; nothing written")
    unknown = [name for name in chosen if name not in presets()]
    if unknown:
        return fail(2, f"unknown preset {', '.join(unknown)}; choose from {_names()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(chosen), encoding="utf-8")
    except OSError as exc:
        return fail(1, f"cannot write {path}: {exc}")
    print(_next_steps(path, chosen))
    return 0


def render(chosen: Sequence[str]) -> str:
    blocks = [f'[[connector]]\npreset = "{name}"\n' for name in dict.fromkeys(chosen)]
    return HEADER + "\n" + "\n".join(blocks)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="truesight init",
        description=f"Write a {CONFIG_NAME} that connects truesight to your systems.",
    )
    parser.add_argument("--preset", action="append", metavar="NAME", help=f"one of {_names()}")
    parser.add_argument("--path", type=Path, default=Path(CONFIG_NAME))
    parser.add_argument("--user", action="store_true", help=f"write {user_config_path()}")
    parser.add_argument("--force", action="store_true", help="overwrite an existing file")
    return parser


def _ask() -> tuple[str, ...]:
    if not sys.stdin.isatty():
        return ()
    names = preset_names()
    print("Which systems hold your incident data?")
    for number, name in enumerate(names, start=1):
        print(f"  {number}. {name:<11} {presets()[name]['description']}")
    try:
        reply = input("Numbers or names, comma-separated: ")
    except EOFError:
        return ()
    return tuple(_choice(part.strip(), names) for part in reply.split(",") if part.strip())


def _choice(part: str, names: Sequence[str]) -> str:
    if part.isdigit() and 1 <= int(part) <= len(names):
        return names[int(part) - 1]
    return part


def _next_steps(path: Path, chosen: Sequence[str]) -> str:
    variables = sorted({v for name in chosen for v in _variables(name)})
    unset = [v for v in variables if not os.environ.get(v)]
    lines = [f"Wrote {path}.", ""]
    if not os.environ.get("TRUESIGHT_LLM_MODEL"):
        lines.append(
            f"Choose a model: TRUESIGHT_LLM_MODEL=provider:model (e.g. {MODEL_EXAMPLE}) "
            "and the provider's API key (e.g. ANTHROPIC_API_KEY)."
        )
    if unset:
        lines.append(f"Set these environment variables (or put them in .env): {', '.join(unset)}")
    lines.append("Then run `truesight check` to test each connection.")
    return "\n".join(lines)


def _variables(name: str) -> tuple[str, ...]:
    return required_variables(Connector.model_validate(apply_preset({"preset": name})))


def _names() -> str:
    return ", ".join(preset_names())
