"""How the shared loop gives an agent its tools.

- **Order.** A model may ask for several tools in one reply. Tools that only look at the document run side by
  side; every other tool runs alone, in the order asked, so a check, a preview or a coverage report always
  sees the save made before it (benchmark review, 22 December 2026: previews drawn beside the save they were
  meant to check showed the look before the change, and 83 of 123 "missing look" flags followed one).
- **Argument shape.** A call whose meaning is plain but whose shape is not (one item given without its list, a
  value for every item given once beside the list, a list sent as text) is put in shape from the tool's own
  schema before it is checked. Nothing is guessed: a value that fits nowhere is still refused.
- **Refused calls are counted.** A call the schema refuses goes back to the agent, and is listed on the
  outcome (`refused_calls`) so wasted turns can be seen.
- **Unexpected errors** inside a tool go back to the agent as one plain sentence.
"""
from __future__ import annotations

import json
import logging
import traceback
from typing import Any, Optional, Sequence

from pydantic import ValidationError
from pydantic_ai import Tool
from pydantic_ai.capabilities import Hooks
from pydantic_ai.exceptions import ModelRetry

from app.agents import file_tools, pages

logger = logging.getLogger(__name__)

# Tools that read the document and change nothing. Everything else runs in order.
SIDE_BY_SIDE = pages.LOOKING | file_tools.NAMES
STATUS_NOTE = "note"   # the status line many tools take; a tool that has no use for it ignores it

_SAFE_ARG_KEYS = ("field_id", "id", "note_id", "page", "pages", "statement", "period", "section", "sheet")


def in_order(tools: Sequence[Any]) -> list[Tool]:
    """The tools with their order set: see the module's first point."""
    return [t if isinstance(t, Tool) else Tool(t, sequential=t.__name__ not in SIDE_BY_SIDE) for t in tools]


# Argument shape ----------------------------------------------------------------

def _resolve(schema: dict, root: dict) -> dict:
    """The schema a `$ref` points at, also inside an optional (`anyOf` with null)."""
    for choice in schema.get("anyOf", []):
        if choice.get("type") != "null":
            schema = choice
            break
    ref = schema.get("$ref", "")
    return root.get("$defs", {}).get(ref.rsplit("/", 1)[-1], {}) if ref else schema


def _from_text(value: Any) -> Any:
    """A list or object sent as JSON text, read; anything else unchanged."""
    if isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def in_shape(args: Any, schema: dict) -> Any:
    """`args` in the shape `schema` asks for, where the call's meaning is plain; else as given."""
    args = _from_text(args)
    if not isinstance(args, dict):
        return args
    props, out = schema.get("properties", {}), dict(args)
    lists = {}
    for name, prop in props.items():
        prop = _resolve(prop, schema)
        if prop.get("type") != "array":
            continue
        item = _resolve(prop.get("items", {}), schema)
        if name in out:
            out[name] = _from_text(out[name])
        if item.get("type") == "object":
            lists[name] = item
            if isinstance(out.get(name), dict):
                out[name] = [out[name]]
    extra = [k for k in out if k not in props]
    if len(lists) == 1:   # one list of items, so a stray value can only belong to its items
        (name, item), = lists.items()
        fields = item.get("properties", {})
        stray = {k: out[k] for k in extra if k in fields}
        given = out.get(name)
        if given is None and any(k in stray for k in item.get("required", [])):
            out[name] = [stray]
        elif given and isinstance(given, list) and all(isinstance(x, dict) for x in given):
            # A stray value that disagrees with an item's own is left where it is, and so refused.
            # `note` beside a list is the status line, never the items' note number.
            stray = {k: v for k, v in stray.items() if k != STATUS_NOTE and all(x.get(k, v) == v for x in given)}
            out[name] = [{**stray, **x} for x in given]
        else:
            stray = {}
        out = {k: v for k, v in out.items() if k not in stray}
    if STATUS_NOTE not in props:
        out.pop(STATUS_NOTE, None)
    return out


# Errors ------------------------------------------------------------------------

def _safe_arg_summary(args: Any) -> str:
    """Compact summary of safe identifying arguments for tool error feedback."""
    if not isinstance(args, dict) or not args:
        return ""
    bits = []
    for k in _SAFE_ARG_KEYS:
        if k in args and args[k] is not None:
            val = args[k]
            if isinstance(val, (int, float, bool)) or (isinstance(val, str) and len(val) <= 40):
                bits.append(f"{k}={val!r}")
            elif isinstance(val, list) and len(val) <= 8 and all(isinstance(x, (int, str)) for x in val):
                bits.append(f"{k}={val!r}")
    return f" ({', '.join(bits)})" if bits else ""


def _refusal(tool: str, error: Exception) -> str:
    """What was wrong with a refused call, without the values given, which can hold document text."""
    if not isinstance(error, ValidationError):
        return f"{tool}: refused"
    where = [f"{'.'.join(map(str, e['loc']))} {e['type']}" for e in error.errors(include_input=False)[:3]]
    return f"{tool}: {'; '.join(where)}"


def safe_traceback(exc: BaseException) -> str:
    """Stack frames and exception type without the message text, so server logs keep a full
    traceback while document text stays out of the log (AGENTS.md, Record everything)."""
    frames = "".join(traceback.format_tb(exc.__traceback__))
    return f"{frames}{type(exc).__name__} (message kept in run transcript)"


def hooks(agent_name: str, tool_errors: list[str], refused_calls: Optional[list[str]] = None) -> Hooks:
    """Puts each call in shape, counts the ones the schema still refuses, and turns an unexpected exception
    inside a tool into a retry the agent sees as one plain sentence naming the tool and identifying
    arguments. The full error goes to the run's transcript; the server log keeps only the error type and
    stack frames so document text cannot leak into it. A tool's own `ModelRetry` refusal passes through
    untouched."""

    def before_validate(ctx, /, *, call, tool_def, args):
        return in_shape(args, tool_def.parameters_json_schema)

    def on_refused(ctx, /, *, call, tool_def, args, error: Exception):
        if refused_calls is not None:
            refused_calls.append(_refusal(call.tool_name, error))
        raise error

    def on_error(ctx, /, *, call, tool_def, args, error: Exception):
        detail = f"{call.tool_name}: {type(error).__name__}: {error}"
        tool_errors.append(detail)
        # Raw tool errors can carry document text, so full detail stays in the run's transcript only.
        logger.warning("Tool error in %s (%s): %s; see the run's transcript.\n%s",
                       agent_name, call.tool_name, type(error).__name__, safe_traceback(error))
        where = _safe_arg_summary(args)
        raise ModelRetry(
            f"The {call.tool_name} tool{where} hit an unexpected problem and did not finish; "
            "try again, or take another approach."
        ) from error

    return Hooks(before_tool_validate=before_validate, tool_validate_error=on_refused, tool_execute_error=on_error)
