"""Check a filled mTool workbook from `output/xbrl.db` using `mtool-check`.

Usage:
    venv/bin/python scripts/check_fill_mtool.py --fill 1
    venv/bin/python scripts/check_fill_mtool.py --fill 1 --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app import db
from app.filing import mtool_verify
from app.utils.paths import UnsafePathError, output_dir, safe_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify an XBRL Agent v2 fill with mtool-check.")
    parser.add_argument("--fill", type=int, required=True, help="Row id in the `fills` table.")
    parser.add_argument("--json", action="store_true", help="Print the raw JSON report.")
    args = parser.parse_args()

    db_path = db.db_path()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT id, run_id, template_path, output_path, status FROM fills WHERE id = ?",
            (args.fill,),
        ).fetchone()
    if row is None:
        print(f"Fill {args.fill} was not found in {db_path}.", file=sys.stderr)
        return 2

    root = output_dir()
    blank = Path(row["template_path"]) if row["template_path"] else None
    filled = Path(row["output_path"]) if row["output_path"] else None
    if blank is not None and not blank.is_absolute():
        blank = root / blank
    if filled is not None and not filled.is_absolute():
        filled = root / filled
    try:
        blank = safe_path(blank) if blank is not None else None
        filled = safe_path(filled) if filled is not None else None
    except UnsafePathError as exc:
        print(f"Fill {args.fill} points outside approved folders: {exc}", file=sys.stderr)
        return 2
    if not blank or not blank.is_file() or not filled or not filled.is_file():
        print(f"Fill {args.fill} is missing its blank or filled workbook on disk.", file=sys.stderr)
        return 2

    result = mtool_verify.verify_fill(filled, blank, db_path=db_path, fill_id=args.fill)
    if args.json:
        print(json.dumps({
            "available": result.available,
            "ok": result.ok,
            "problems": result.problems,
            "looks": result.looks,
            "not_checked": result.not_checked,
            "error": result.error,
        }, indent=2))
    else:
        print(mtool_verify.format_findings(result))
        if result.not_checked:
            print("Not checked: " + "; ".join(result.not_checked))

    if not result.available or result.error:
        return 2
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
