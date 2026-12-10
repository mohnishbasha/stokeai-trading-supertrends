# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends db backup`: wrap `pg_dump --format=custom` (PRD FR-911, ADR-105).

Connection parameters reach `pg_dump` through the libpq environment (`PGHOST`, `PGPORT`,
`PGUSER`, `PGPASSWORD`, `PGDATABASE`), never through the command line, so the password is not
visible in the process list and is never logged. The dump goes to a 0600 file.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

from sqlalchemy.engine import make_url

from supertrends.errors import ConfigError

__all__ = ["BackupError", "backup", "libpq_env"]


class BackupError(ConfigError):
    """The backup could not be made (pg_dump missing or failed). Messages carry no secrets."""


def libpq_env(url: str, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment for libpq tools from a database URL."""
    parsed = make_url(url)
    env = dict(os.environ if base is None else base)
    for key, value in (
        ("PGHOST", parsed.host),
        ("PGPORT", str(parsed.port) if parsed.port else None),
        ("PGUSER", parsed.username),
        ("PGPASSWORD", parsed.password),
        ("PGDATABASE", parsed.database),
    ):
        if value:
            env[key] = value
        else:
            env.pop(key, None)
    return env


def backup(url: str, out: Path, *, pg_dump: str = "pg_dump") -> int:
    """Write a custom-format dump of the database at `url` to `out`; return its size in bytes."""
    exe = shutil.which(pg_dump)
    if exe is None:
        msg = "pg_dump not found on PATH; install the PostgreSQL client tools"
        raise BackupError(msg)
    out = Path(out)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell, no secrets in argv
            [exe, "--format=custom", "--no-password"],
            env=libpq_env(url),
            stdout=fd,
            stderr=subprocess.PIPE,
            check=False,
        )
    finally:
        os.close(fd)
    if proc.returncode != 0:
        out.unlink(missing_ok=True)
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        msg = f"pg_dump failed (exit {proc.returncode}): {detail[-1] if detail else 'no output'}"
        raise BackupError(msg)
    return out.stat().st_size
