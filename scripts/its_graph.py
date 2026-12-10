#!/usr/bin/env python3
"""ITS selector: choose integration (pytest) tests for a change.

The Go unit suite is deliberately NOT selected — it runs in full (it costs
seconds). This selector answers one question: which files under
integration-tests/ should the Testing Farm run for this change?

The import graph is parsed from the repository's Go sources (no Go
toolchain needed), so the selector runs on any guest with python3 and
pyyaml — including the Testing Farm guests, which have neither go nor a
system PyYAML.

Mechanisms, all validated by scripts/its_lint_map.py:
- A changed test file (integration-tests/test_*.py) always runs.
- Any other change under integration-tests/ (helpers, requirements) is not
  attributable to a surface and requests a full run.
- integration_by_go_file: exact-file mapping for precise selection (a change
  to connect_cmd.go runs test_connect.py). Applies only when no other
  changed package affects the same package.
- integration_by_package: package-level mapping, selected when the package
  is in the affected closure of the change (the import graph decides which
  packages are affected). Conservative fallback for library and multi-file
  changes.

The selection logic lives in compute_selection() so that
scripts/its_backfill.py can replay the exact same code against historical
PR states.

The YAML map carries policy only. Must run from the repository root. Output
JSON is consumed by systemtest/tests/integration/test.sh (upstream runs
only). Must run from the repository root. Output JSON is consumed by
systemtest/tests/integration/test.sh.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise SystemExit("PyYAML is required. Install with: pip install pyyaml") from exc

# Top-level directories scanned for Go packages when deriving the import
# graph. The graph is parsed from the repository's Go sources so the
# selector works on any guest with python3 — no Go toolchain needed.
GO_SOURCE_ROOTS = ("cmd", "internal", "pkg", "varlink")

TEST_FILE_RE = re.compile(r"integration-tests/test_[^/]+\.py")


def run_git(args: list[str]) -> str:
    result = subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    )
    return result.stdout


def git_changed_files(base: str, head: str) -> list[str]:
    files = run_git(["diff", "--name-only", f"{base}...{head}"]).splitlines()
    return sorted({line.strip() for line in files if line.strip()})


def parse_module_path(root: Path) -> str:
    go_mod = root / "go.mod"
    if not go_mod.is_file():
        raise SystemExit("go.mod not found — run from the repository root")
    for line in go_mod.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("module "):
            return line.split(None, 1)[1].strip().strip('"')
    raise SystemExit("no module directive in go.mod")


def scan_packages(module: str, root: Path) -> list[dict[str, Any]]:
    """Walk the Go sources and derive each package's module-internal imports.

    Production files only (no *_test.go): the question is which packages a
    change affects in the shipped binaries, and test-only imports do not
    create production dependencies.
    """
    import_re = re.compile(r'"(' + re.escape(module) + r'/[^"]+)"')
    packages: list[dict[str, Any]] = []
    for go_root in GO_SOURCE_ROOTS:
        base = root / go_root
        if not base.is_dir():
            continue
        for directory, _dirs, files in os.walk(base):
            go_files = [
                name
                for name in files
                if name.endswith(".go") and not name.endswith("_test.go")
            ]
            if not go_files:
                continue
            rel = Path(directory).relative_to(root)
            imports: set[str] = set()
            for name in go_files:
                content = (Path(directory) / name).read_text(
                    encoding="utf-8", errors="replace"
                )
                imports.update(import_re.findall(content))
            packages.append(
                {
                    "path": module + "/" + rel.as_posix(),
                    "dir": str(directory),
                    "imports": sorted(imports),
                }
            )
    return packages


def build_context() -> dict[str, Any]:
    """Import graph context, built once and reused for many selections."""
    root = Path(run_git(["rev-parse", "--show-toplevel"]).strip())
    module = parse_module_path(root)
    packages = scan_packages(module, root)
    by_path = {package["path"]: package for package in packages}
    reverse: dict[str, set[str]] = {package["path"]: set() for package in packages}
    for package in packages:
        for imported in package["imports"]:
            if imported in by_path:
                reverse[imported].add(package["path"])
    dir_to_path = {package["dir"]: package["path"] for package in packages}
    return {
        "module": module,
        "reverse": reverse,
        "dir_to_path": dir_to_path,
        "root": root,
    }


def repo_root() -> Path:
    return Path(run_git(["rev-parse", "--show-toplevel"]).strip())


def files_to_packages(
    changed_files: list[str], ctx: dict[str, Any]
) -> set[str]:
    """Map changed .go files to their package import paths."""
    packages = set()
    for file_path in changed_files:
        if not file_path.endswith(".go"):
            continue
        absolute_dir = (ctx["root"] / file_path).resolve().parent
        package = ctx["dir_to_path"].get(str(absolute_dir))
        if package:
            packages.add(package)
    return packages


def affected_closure(changed: set[str], reverse: dict[str, set[str]]) -> set[str]:
    """Changed packages plus every module package transitively importing them."""
    seen = set(changed)
    stack = list(changed)
    while stack:
        current = stack.pop()
        for importer in reverse.get(current, ()):
            if importer not in seen:
                seen.add(importer)
                stack.append(importer)
    return seen


def to_relative(packages: set[str], module: str) -> list[str]:
    prefix = module + "/"
    return sorted(
        "./" + path[len(prefix):] if path.startswith(prefix) else "./" + path
        for path in packages
    )


def to_import(rel_package: str, module: str) -> str:
    return module + "/" + rel_package[2:]


def compile_patterns(patterns: list[str]) -> list[re.Pattern[str]]:
    return [re.compile(pattern) for pattern in patterns]


def matches_any(path: str, patterns: list[re.Pattern[str]]) -> bool:
    return any(pattern.search(path) for pattern in patterns)


def load_config(map_file: str) -> dict[str, Any]:
    with open(map_file, "r", encoding="utf-8") as file:
        loaded = yaml.safe_load(file)
    return loaded if isinstance(loaded, dict) else {}


def compute_selection(
    config: dict[str, Any],
    changed_files: list[str],
    ctx: dict[str, Any],
    base: str = "",
    head: str = "",
) -> dict[str, Any]:
    """The single source of truth for selection. Replayed by its_backfill."""
    module = ctx["module"]
    reverse = ctx["reverse"]

    ignore = compile_patterns(config.get("ignore_patterns", []))
    docs = compile_patterns(config.get("docs_only_patterns", []))
    fallback = compile_patterns(config.get("fallback_patterns", []))

    considered = [
        path for path in changed_files if not matches_any(path, ignore)
    ]
    docs_only = bool(considered) and all(
        matches_any(path, docs) for path in considered
    )

    reasons: list[str] = []
    full_triggers = [
        path for path in considered if matches_any(path, fallback)
    ]
    run_full = bool(full_triggers)
    if not considered:
        run_full = True
        reasons.append("no-considered-files")
    if full_triggers:
        reasons.extend(f"full-trigger:{path}" for path in full_triggers)

    # A changed test file always runs. Any other change under
    # integration-tests/ (helpers, requirements) forces a full run.
    changed_test_files = [
        path for path in considered if TEST_FILE_RE.fullmatch(path)
    ]
    for path in considered:
        if path.startswith("integration-tests/") and not TEST_FILE_RE.fullmatch(
            path
        ):
            run_full = True
            reasons.append(f"full-trigger:{path}")

    changed_packages = files_to_packages(changed_files, ctx)
    affected = affected_closure(changed_packages, reverse)

    smoke = config.get("smoke", {})
    smoke_pytest = set(smoke.get("pytest_files", []))

    if run_full:
        selected_pytest: set[str] = set()
    else:
        selected_pytest = set(smoke_pytest) | set(changed_test_files)
        if changed_packages:
            go_file_map = config.get("integration_by_go_file") or {}
            pkg_map = config.get("integration_by_package") or {}

            # Changed .go files grouped by package (import paths).
            files_by_pkg: dict[str, list[str]] = {}
            for path in changed_files:
                if not path.endswith(".go"):
                    continue
                absolute_dir = (ctx["root"] / path).resolve().parent
                pkg = ctx["dir_to_path"].get(str(absolute_dir))
                if pkg:
                    files_by_pkg.setdefault(pkg, []).append(path)

            # A directly changed package can be covered by exact file
            # mappings only when no other changed package affects it.
            affected_by_others: set[str] = set()
            for pkg in changed_packages:
                rest = changed_packages - {pkg}
                if rest:
                    affected_by_others |= affected_closure(rest, reverse)
            precisely_coverable = changed_packages - affected_by_others

            exact_tests: set[str] = set()
            precisely_covered_rel: set[str] = set()
            for pkg, files in files_by_pkg.items():
                if pkg in precisely_coverable and all(
                    path in go_file_map for path in files
                ):
                    precisely_covered_rel.add(to_relative({pkg}, module)[0])
                    for path in files:
                        exact_tests.update(go_file_map[path])

            for rel_pkg, pytest_files in pkg_map.items():
                pkg = to_import(rel_pkg, module)
                if pkg in affected and rel_pkg not in precisely_covered_rel:
                    selected_pytest.update(pytest_files)

            selected_pytest |= exact_tests
            if precisely_covered_rel:
                reasons.extend(
                    f"precise-file-map:{pkg}"
                    for pkg in sorted(precisely_covered_rel)
                )
        else:
            reasons.append("no-go-packages-changed-smoke")

    risk = "high" if run_full else ("low" if docs_only else "medium")

    selection_trace: dict[str, list[str]] = {}
    for package in sorted(changed_packages):
        closure = affected_closure({package}, reverse)
        selection_trace[to_relative({package}, module)[0]] = sorted(
            to_relative(closure - {package}, module)
        )

    return {
        "strategy": "import-graph",
        "base": base,
        "head": head,
        "changed_files": changed_files,
        "considered_files": considered,
        "ignored_files": sorted(set(changed_files) - set(considered)),
        "docs_only_change": docs_only,
        "changed_packages": to_relative(changed_packages, module),
        "affected_packages": to_relative(affected, module),
        "affected_packages_count": len(affected),
        "selection_trace": selection_trace,
        "selected_pytest_files": sorted(selected_pytest),
        "run_full_integration": run_full,
        "risk_level": risk,
        "reasons": sorted(set(reasons)),
    }


def count_integration_files() -> int:
    directory = Path("integration-tests")
    if not directory.is_dir():
        return 0
    return len(list(directory.glob("test_*.py")))


def render_summary_md(selection: dict[str, Any]) -> str:
    """One-page PR summary of what the selector runs."""
    total = count_integration_files()
    selected = selection["selected_pytest_files"]
    lines = ["## ITS Selection", ""]
    if selection["run_full_integration"]:
        lines.append(
            "Full run: the selector requests the complete suite "
            f"(`{', '.join(selection['reasons'])}`)."
        )
    else:
        lines.append(
            f"**Runs {len(selected)} of {total}** integration test files "
            "on the Testing Farm:"
        )
        lines.append("")
        lines.extend(f"- `{path}`" for path in selected)
    lines += [
        "",
        f"Risk level: `{selection['risk_level']}` · "
        f"Affected packages: `{selection['affected_packages_count']}` · "
        f"Reasons: `{', '.join(selection['reasons']) or 'none'}`",
    ]
    trace = selection.get("selection_trace") or {}
    if trace:
        lines += [
            "",
            "### Why (import graph)",
            "",
            "| Changed package | Transitive importers |",
            "|---|---|",
        ]
        for package, importers in sorted(trace.items()):
            cell = ", ".join(f"`{item}`" for item in importers) or "*(none)*"
            lines.append(f"| `{package}` | {cell} |")
    lines += [
        "",
        "> Selection is derived from the import graph. The full suite "
        "still runs after every merge to main, and fallback triggers "
        "(go.mod, conftest, utils, systemtest, selinux, non-test "
        "integration-tests changes) always request a full run.",
    ]
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--base", help="Base git ref/sha (with --head)")
    source.add_argument("--files", help="Comma-separated changed file list")
    parser.add_argument("--head", help="Head git ref/sha (with --base)")
    parser.add_argument("--map-file", default="scripts/its_test_map.yml")
    parser.add_argument("--output-json", default="its-selection.json")
    parser.add_argument(
        "--summary-md", default="", help="Optional markdown summary path"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.base:
        if not args.head:
            raise SystemExit("--head is required with --base")
        changed_files = git_changed_files(args.base, args.head)
    else:
        changed_files = sorted(
            {item.strip() for item in args.files.split(",") if item.strip()}
        )

    config = load_config(args.map_file)
    ctx = build_context()
    selection = compute_selection(config, changed_files, ctx, args.base or "", args.head or "")

    if selection["run_full_integration"]:
        pytest_cmd = "pytest -v integration-tests"
    else:
        selected = selection["selected_pytest_files"]
        pytest_cmd = (
            "pytest -v " + " ".join(selected)
            if selected
            else "pytest -v integration-tests/test_version.py"
        )
    selection["recommended_commands"] = {"pytest": pytest_cmd}

    with open(args.output_json, "w", encoding="utf-8") as file:
        json.dump(selection, file, indent=2, sort_keys=True)
        file.write("\n")

    if args.summary_md:
        with open(args.summary_md, "w", encoding="utf-8") as file:
            file.write(render_summary_md(selection) + "\n")

    print(json.dumps(selection, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
