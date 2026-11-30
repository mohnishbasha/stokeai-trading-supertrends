#!/usr/bin/env python3
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Fail when config/scoring.yaml changed in content without a `scoring.version` bump (FR-331).

Compares the `config_hash` of the working-tree config with the one at `--base-ref` (default
`origin/develop`). Comments and key order do not change the hash. Exit 0 when the hash is
unchanged or the version increased, 1 when the hash changed and the version did not increase,
2 on usage or git errors.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import yaml

from supertrends.errors import ConfigError
from supertrends.scoring.config import ScoringConfig, config_hash, parse_scoring_config

DEFAULT_PATH = "config/scoring.yaml"
DEFAULT_BASE = "origin/develop"


def _parse(text: str) -> ScoringConfig:
    return parse_scoring_config(yaml.safe_load(text))


def _base_text(ref: str, path: str) -> str | None:
    """The file at `ref`, or None when the ref exists but the file does not."""
    ok = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if ok.returncode != 0:
        raise SystemExit(f"error: base ref {ref!r} not found (fetch it first)") from None
    shown = subprocess.run(
        ["git", "show", f"{ref}:{path}"], capture_output=True, text=True, check=False
    )
    return shown.stdout if shown.returncode == 0 else None


def evaluate(base: ScoringConfig | None, head: ScoringConfig) -> tuple[bool, str]:
    """(ok, message) for a base and head config."""
    if base is None:
        return True, "no base config; treated as a new config"
    if config_hash(base) == config_hash(head):
        return True, f"config hash unchanged ({config_hash(head)})"
    old, new = base.scoring.version, head.scoring.version
    if new > old:
        return True, f"config changed and scoring.version bumped {old} -> {new}"
    return False, (
        f"config/scoring.yaml changed ({config_hash(base)} -> {config_hash(head)}) but "
        f"scoring.version is {new} (base {old}); bump scoring.version (FR-331)"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-ref", default=DEFAULT_BASE)
    parser.add_argument("--path", default=DEFAULT_PATH)
    args = parser.parse_args(argv)
    try:
        head = _parse(Path(args.path).read_text(encoding="utf-8"))
    except (OSError, ConfigError, yaml.YAMLError) as exc:
        print(f"error: cannot load {args.path}: {exc}", file=sys.stderr)  # noqa: T201
        return 2
    try:
        text = _base_text(args.base_ref, args.path)
    except SystemExit as exc:
        print(exc, file=sys.stderr)  # noqa: T201
        return 2
    base: ScoringConfig | None = None
    if text is not None:
        try:
            base = _parse(text)
        except (ConfigError, yaml.YAMLError):
            # The base predates a schema change; the content differs by definition.
            print("note: base config does not validate under the current schema", file=sys.stderr)  # noqa: T201
            base_version = yaml.safe_load(text).get("scoring", {}).get("version", 0)
            if head.scoring.version > base_version:
                print("ok: scoring.version bumped")  # noqa: T201
                return 0
            print("error: bump scoring.version (FR-331)", file=sys.stderr)  # noqa: T201
            return 1
    ok, message = evaluate(base, head)
    print(("ok: " if ok else "error: ") + message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
