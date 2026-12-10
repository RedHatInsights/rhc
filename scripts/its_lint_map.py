#!/usr/bin/env python3
"""Lint the ITS test map so drift becomes loud instead of silent.

Checks that the map still describes reality:
- every smoke go package exists and contains Go files
- every pytest file referenced by the map exists on disk
- every integration_by_go_file key is a tracked Go file
- every integration_by_package key is a real Go package

Policy patterns (ignore/docs/fallback) only warn when they match nothing,
because they are allowed to describe paths that may not exist yet.

Exit code 1 when any error is found — wire into CI so a renamed file turns
a check red instead of silently degrading selection.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from its_graph import GO_SOURCE_ROOTS  # noqa: E402

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise SystemExit("PyYAML is required. Install with: pip install pyyaml") from exc


def git_tracked_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files"], check=True, capture_output=True, text=True
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def pattern_matches(pattern: str, tracked: list[str]) -> bool:
    compiled = re.compile(pattern)
    return any(compiled.search(path) for path in tracked)


def check_go_package(package: str) -> str | None:
    directory = package.removeprefix("./")
    path = Path(directory)
    if not path.is_dir():
        return f"go package '{package}' is not a directory"
    if not any(path.glob("*.go")):
        return f"go package '{package}' contains no .go files"
    return None


def check_pytest_file(pytest_file: str) -> str | None:
    if not Path(pytest_file).is_file():
        return f"pytest file '{pytest_file}' does not exist"
    return None


def lint(config: dict[str, Any], tracked: list[str]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    smoke = config.get("smoke", {})
    for pytest_file in smoke.get("pytest_files", []):
        finding = check_pytest_file(pytest_file)
        if finding:
            errors.append(f"smoke: {finding}")

    for go_file, pytest_files in (
        config.get("integration_by_go_file") or {}
    ).items():
        if go_file not in tracked:
            errors.append(
                f"integration_by_go_file: '{go_file}' is not a tracked file "
                "(renamed or deleted?)"
            )
        for pytest_file in pytest_files:
            finding = check_pytest_file(pytest_file)
            if finding:
                errors.append(
                    f"integration_by_go_file['{go_file}']: {finding}"
                )

    for package, pytest_files in (
        config.get("integration_by_package") or {}
    ).items():
        finding = check_go_package(package)
        if finding:
            errors.append(f"integration_by_package: {finding}")
        for pytest_file in pytest_files:
            finding = check_pytest_file(pytest_file)
            if finding:
                errors.append(
                    f"integration_by_package['{package}']: {finding}"
                )

    for key in ("ignore_patterns", "docs_only_patterns", "fallback_patterns"):
        for pattern in config.get(key, []):
            if not pattern_matches(pattern, tracked):
                warnings.append(f"{key}: pattern '{pattern}' matches no tracked file")

    # Every test file must be reachable by selection somewhere (smoke,
    # integration_by_go_file, or integration_by_package); an unmapped test
    # file would only run when itself changed or on full runs.
    mapped = set(smoke.get("pytest_files", []))
    for pytest_files in (config.get("integration_by_go_file") or {}).values():
        mapped.update(pytest_files)
    for pytest_files in (config.get("integration_by_package") or {}).values():
        mapped.update(pytest_files)
    for tracked_file in tracked:
        if (
            re.fullmatch(r"integration-tests/test_[^/]+\.py", tracked_file)
            and tracked_file not in mapped
        ):
            errors.append(
                f"unmapped test file: '{tracked_file}' is not referenced by "
                "smoke, integration_by_go_file, or integration_by_package — "
                "it would not run when its code changes"
            )

    # The import graph only scans the configured top-level roots; a new
    # top-level Go directory outside them would be invisible to selection.
    for entry in Path(".").iterdir():
        if (
            entry.is_dir()
            and entry.name not in GO_SOURCE_ROOTS
            and not entry.name.startswith(".")
            and any(entry.glob("*.go"))
        ):
            errors.append(
                f"unscanned Go directory: '{entry.name}/' contains .go files "
                f"but is not in GO_SOURCE_ROOTS {GO_SOURCE_ROOTS} — packages "
                "there are invisible to the import graph"
            )

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map-file", default="scripts/its_test_map.yml")
    args = parser.parse_args()

    with open(args.map_file, "r", encoding="utf-8") as file:
        config = yaml.safe_load(file) or {}

    errors, warnings = lint(config, git_tracked_files())

    for warning in warnings:
        print(f"warning: {warning}")
    for error in errors:
        print(f"error: {error}")

    print(
        f"\n{len(errors)} error(s), {len(warnings)} warning(s) in {args.map_file}"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
