"""Optional workbook verification via `mtool-check` for CLI evaluation scripts.

On machines where `~/Desktop/mtool-check/mtool-check` is installed, runs
`mtool-check check --json` against a filled workbook, its blank template, and
the fill record in `xbrl.db`. Recomputes Excel formulas independently of
cached values and surfaces real cell/total mismatches.

When `mtool-check` is absent (e.g. Windows or Azure), returns
`available=False` cleanly.
"""
from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.utils.paths import operator_path, safe_path

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True)
class VerifyResult:
    available: bool
    ok: bool = True
    problems: list[dict[str, Any]] = field(default_factory=list)
    looks: list[dict[str, Any]] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    error: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)


def locate() -> Optional[Path]:
    """Return the local Mac `mtool-check` executable path when present, else None."""
    default = operator_path(Path.home() / "Desktop" / "mtool-check" / "mtool-check")
    return default if default.is_file() else None


def verify_fill(
    filled_path: Path,
    blank_path: Path,
    *,
    db_path: Optional[Path] = None,
    fill_id: Optional[int] = None,
    record_json: Optional[Path] = None,
    executable: Optional[Path] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> VerifyResult:
    """Run `mtool-check check --json` without a shell. Never raises on tool errors."""
    exe_raw = executable if executable is not None else locate()
    if exe_raw is None:
        return VerifyResult(available=False)
    exe = operator_path(exe_raw)
    if not exe.is_file():
        return VerifyResult(available=False)
    safe_filled = safe_path(filled_path)
    safe_blank = safe_path(blank_path)
    cmd = [str(exe), "check", str(safe_filled), "--blank", str(safe_blank), "--json"]
    if record_json is not None:
        cmd += ["--record", str(safe_path(record_json))]
    elif db_path is not None and fill_id is not None:
        cmd += ["--record", str(safe_path(db_path)), "--fill", str(int(fill_id))]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("mtool-check could not run: %s", exc)
        return VerifyResult(available=True, ok=False, error=f"mtool-check could not run: {exc}")

    if proc.returncode not in (0, 1):
        detail = (proc.stderr or "").strip() or (proc.stdout or "").strip()
        msg = detail.splitlines()[0] if detail else f"exit code {proc.returncode}"
        return VerifyResult(available=True, ok=False, error=f"mtool-check failed: {msg}")
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return VerifyResult(available=True, ok=False, error=f"mtool-check returned unreadable JSON: {exc}")
    if not isinstance(payload, dict):
        return VerifyResult(available=True, ok=False, error="mtool-check returned JSON that is not an object.")

    if isinstance(payload.get("findings"), list):
        findings = payload["findings"]
        problems = [item for item in findings if isinstance(item, dict) and item.get("level") == "problem"]
        looks = [item for item in findings if isinstance(item, dict) and item.get("level") == "look"]
    else:
        problems = _as_list(payload.get("problems"))
        looks = _as_list(payload.get("looks") or payload.get("look"))
    not_checked = [str(x) for x in _as_list(payload.get("not_checked"))]
    return VerifyResult(
        available=True,
        ok=(proc.returncode == 0 and not problems),
        problems=problems,
        looks=looks,
        not_checked=not_checked,
        raw=payload,
    )


def _as_list(val: Any) -> list:
    return list(val) if isinstance(val, list) else []


def _format_item(item: Any) -> str:
    if not isinstance(item, dict):
        return f"- {item}"
    where = str(item.get("where") or f"{item.get('sheet') or ''} {item.get('cell') or ''}").strip()
    msg = item.get("message") or item.get("detail") or item.get("kind") or str(item)
    return f"- {where + ': ' if where else ''}{msg}"


def format_findings(result: VerifyResult, *, limit: int = 12) -> str:
    """Plain-English summary of `mtool-check` problems and items to look at."""
    if not result.available:
        return "mtool-check is not installed on this machine; workbook formulas were not checked."
    if result.error:
        return result.error
    if not result.problems:
        if not result.ok:
            return "mtool-check exited with a failure and listed no problems."
        head = f"mtool-check passed with no problems ({len(result.looks)} item(s) to look at)."
        if not result.looks:
            return head
        lines = [head, *(_format_item(item) for item in result.looks[:limit])]
        if len(result.looks) > limit:
            lines.append(f"... and {len(result.looks) - limit} more.")
        return "\n".join(lines)
    lines = [f"mtool-check found {len(result.problems)} problem(s) in the filled workbook:"]
    lines.extend(_format_item(item) for item in result.problems[:limit])
    if len(result.problems) > limit:
        lines.append(f"... and {len(result.problems) - limit} more.")
    if result.looks:
        lines.append(f"Also {len(result.looks)} item(s) to look at.")
    return "\n".join(lines)
