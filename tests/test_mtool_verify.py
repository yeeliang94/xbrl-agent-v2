"""Tests for mtool-check verification wrapper."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from app.filing import mtool_verify


def test_verify_fill_returns_unavailable_when_tool_is_absent(tmp_path):
    res = mtool_verify.verify_fill(tmp_path / "f.xlsx", tmp_path / "b.xlsx", executable=tmp_path / "missing")
    assert res.available is False
    assert "not installed" in mtool_verify.format_findings(res)


def test_verify_fill_parses_problems_and_formats_plainly(tmp_path, monkeypatch):
    fake_exe = tmp_path / "mtool-check"
    fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
    payload = {
        "problems": [
            {"sheet": "SOFP", "cell": "E42", "message": "Total not as recorded: expected 1000, sum is 900."},
        ],
        "looks": [{"sheet": "SOFP", "cell": "E10", "message": "Check against source."}],
        "not_checked": ["mTool Validate"],
    }

    def fake_run(cmd, **kwargs):
        assert "--json" in cmd and "--fill" in cmd
        return SimpleNamespace(returncode=1, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(mtool_verify.subprocess, "run", fake_run)
    res = mtool_verify.verify_fill(
        tmp_path / "filled.xlsx",
        tmp_path / "blank.xlsx",
        db_path=tmp_path / "xbrl.db",
        fill_id=7,
        executable=fake_exe,
    )
    assert res.available is True
    assert res.ok is False
    assert len(res.problems) == 1
    summary = mtool_verify.format_findings(res)
    assert "SOFP E42" in summary and "Total not as recorded" in summary


def test_verify_fill_reports_clean_pass(tmp_path, monkeypatch):
    fake_exe = tmp_path / "mtool-check"
    fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(
        mtool_verify.subprocess,
        "run",
        lambda cmd, **k: SimpleNamespace(returncode=0, stdout=json.dumps({"problems": [], "looks": []}), stderr=""),
    )
    res = mtool_verify.verify_fill(tmp_path / "filled.xlsx", tmp_path / "blank.xlsx", executable=fake_exe)
    assert res.available is True and res.ok is True
    assert "no problems" in mtool_verify.format_findings(res)

    failed_empty = mtool_verify.VerifyResult(available=True, ok=False, problems=[])
    assert "failure" in mtool_verify.format_findings(failed_empty)


def test_verify_fill_rejects_paths_outside_approved_folders(tmp_path):
    import pytest
    from app.utils.paths import UnsafePathError

    fake_exe = tmp_path / "mtool-check"
    fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
    outside = Path("/etc/hosts")
    with pytest.raises(UnsafePathError):
        mtool_verify.verify_fill(outside, tmp_path / "blank.xlsx", executable=fake_exe)
    with pytest.raises(UnsafePathError):
        mtool_verify.verify_fill(tmp_path / "filled.xlsx", tmp_path / "blank.xlsx", db_path=outside, fill_id=1, executable=fake_exe)


def test_verify_fill_handles_non_object_json_and_blank_error_output(tmp_path, monkeypatch):
    fake_exe = tmp_path / "mtool-check"
    fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")

    for raw in ("null", "[]"):
        monkeypatch.setattr(
            mtool_verify.subprocess,
            "run",
            lambda cmd, raw=raw, **k: SimpleNamespace(returncode=0, stdout=raw, stderr=""),
        )
        res = mtool_verify.verify_fill(tmp_path / "filled.xlsx", tmp_path / "blank.xlsx", executable=fake_exe)
        assert res.available is True and res.ok is False and res.error is not None

    monkeypatch.setattr(
        mtool_verify.subprocess,
        "run",
        lambda cmd, **k: SimpleNamespace(returncode=2, stdout="   \n", stderr="\n  "),
    )
    res = mtool_verify.verify_fill(tmp_path / "filled.xlsx", tmp_path / "blank.xlsx", executable=fake_exe)
    assert res.available is True and res.ok is False and "exit code 2" in (res.error or "")


def test_check_fill_mtool_script_starts_from_repo_root():
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "scripts" / "check_fill_mtool.py"
    proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    assert "--fill" in proc.stdout
