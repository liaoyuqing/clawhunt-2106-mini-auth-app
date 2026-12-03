"""Run the migration and the test-suite and persist UTF-8 evidence logs.

Usage (DATABASE_URL and IDENTITY_SIGNING_KEY must be in the environment):

    python scripts/collect_evidence.py

Every command is executed in a subprocess, its stdout/stderr captured and
written to docs/checks/<name>.log as UTF-8.  A non-zero exit code marks the
whole run as FAILED.  The connection string is never written to any log."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "docs" / "checks"


def run(name: str, args: list[str], env: dict | None = None) -> int:
    """Run one command, capture output, write a UTF-8 log, return exit code."""
    proc = subprocess.run(
        args, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=os.environ.copy() if env is None else env,
    )
    printable = ["python"] if Path(args[0]).name.lower().startswith("python") else args
    stderr_text = "\n".join(
        line
        for line in (proc.stderr or "").splitlines()
        if not any(
            marker in line
            for marker in (
                "site-packages",
                "PytestDeprecationWarning",
                "asyncio_default_fixture_loop_scope",
                "event loop scope",
                "warnings.warn",
            )
        )
    )
    body = (
        "$ " + " ".join(printable) + "\n"
        + "--- stdout ---\n" + (proc.stdout or "")
        + "--- stderr ---\n" + stderr_text
        + "\n[exit_code] " + str(proc.returncode) + "\n"
    )
    CHECKS.mkdir(parents=True, exist_ok=True)
    (CHECKS / (name + ".log")).write_text(body, encoding="utf-8")
    tail = [line for line in (proc.stdout or "").strip().splitlines() if line.strip()]
    print(name, "exit_code=", proc.returncode, "|", tail[-1] if tail else "")
    return proc.returncode


def main() -> int:
    if not os.environ.get("DATABASE_URL"):
        print("DATABASE_URL is required in the environment")
        return 2
    python = sys.executable
    steps = [
        ("alembic-upgrade", [python, "-m", "alembic", "upgrade", "head"]),
        ("alembic-current", [python, "-m", "alembic", "current"]),
        ("alembic-check", [python, "-m", "alembic", "check"]),
        ("alembic-downgrade", [python, "-m", "alembic", "downgrade", "base"]),
        ("alembic-upgrade-again", [python, "-m", "alembic", "upgrade", "head"]),
        ("pytest-full", [python, "-m", "pytest", "-o", "addopts=", "-q"]),
        ("ac-probe", [python, "scripts/ac_probe.py"]),
    ]
    # The pure unit subset provably runs with no database at all.
    no_db_env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    steps.append(
        ("pytest-nodb", [python, "-m", "pytest", "-o", "addopts=", "-q",
                         "-m", "not db"], no_db_env)
    )
    failed = []
    for step in steps:
        name, args = step[0], step[1]
        code = run(name, args, step[2] if len(step) > 2 else None)
        if code != 0:
            failed.append(name + "=" + str(code))
    summary = "RESULT: " + ("PASS" if not failed else "FAIL (" + ", ".join(failed) + ")")
    (CHECKS / "SUMMARY.md").write_text(
        "# Evidence summary\n\n" + summary + "\n", encoding="utf-8"
    )
    print(summary)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())