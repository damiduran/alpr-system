#!/usr/bin/env python3
"""Local ALPR MCP self-describing contract check & Scarecrow sync helper.

Zero-CI replacement for cross-repo GitHub Actions:
1. Validates via Python AST that `alpr_mcp_server.py` defines server `instructions`
   and a non-empty `description` for every `@server.tool(...)` so connected agents
   (like EVIE Scarecrow) can rely on live MCP schemas as the single source of truth.
2. In `--pre-push` mode, stays silent unless `alpr_mcp_server.py` is part of the
   pushed diff; when it changes, enforces the contract and prints the 1-line
   Railway restart command to refresh Scarecrow's live SSE MCP session.
3. In `--restart-scarecrow` mode, restarts the `scarecrow` Railway service directly.
"""

from __future__ import annotations

import argparse
import ast
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ZERO_SHA = "0" * 40
MCP_REL_PATH = "alpr_mcp_server.py"


def _resolve_string_node(node: ast.AST, string_constants: Dict[str, str]) -> Optional[str]:
    """Resolve a literal string, concatenated string, or module-level string constant."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in string_constants:
        return string_constants[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _resolve_string_node(node.left, string_constants)
        right = _resolve_string_node(node.right, string_constants)
        if left is not None and right is not None:
            return left + right
    return None


def extract_mcp_contract(mcp_file: Path) -> Tuple[bool, List[Tuple[str, str]]]:
    """Parse `alpr_mcp_server.py` with AST and return `(has_instructions, [(name, description), ...])`."""
    tree = ast.parse(mcp_file.read_text(encoding="utf-8"), filename=str(mcp_file))

    string_constants: Dict[str, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            resolved = _resolve_string_node(stmt.value, string_constants)
            if resolved is not None:
                string_constants[stmt.targets[0].id] = resolved

    has_instructions = False
    tools: List[Tuple[str, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "MCPServer":
            for kw in node.keywords:
                if kw.arg == "instructions":
                    val = _resolve_string_node(kw.value, string_constants)
                    if val and val.strip():
                        has_instructions = True

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == "tool"
                ):
                    name = node.name
                    description = ""
                    for kw in dec.keywords:
                        if kw.arg == "name":
                            resolved_name = _resolve_string_node(kw.value, string_constants)
                            if resolved_name:
                                name = resolved_name.strip()
                        elif kw.arg == "description":
                            resolved_desc = _resolve_string_node(kw.value, string_constants)
                            if resolved_desc:
                                description = resolved_desc.strip()
                    tools.append((name, description))

    return has_instructions, tools


def validate_mcp_contract(mcp_file: Path) -> Tuple[List[str], List[str]]:
    """Return `(tool_names, errors)` for the ALPR MCP server module."""
    has_instructions, tools = extract_mcp_contract(mcp_file)
    errors: List[str] = []

    if not has_instructions:
        errors.append(
            f"{mcp_file.name}: MCPServer(...) must pass non-empty `instructions=...` "
            "so connected agents receive authoritative guidance automatically."
        )

    if not tools:
        errors.append(f"{mcp_file.name}: No @server.tool(...) definitions found.")

    tool_names: List[str] = []
    for name, desc in tools:
        tool_names.append(name)
        if not desc:
            errors.append(
                f"{mcp_file.name}: Tool '{name}' is missing a non-empty `description=...`."
            )

    return tool_names, errors


def get_pushed_changed_files(repo_root: Path, stdin_lines: List[str]) -> List[str]:
    """Determine files changed across git pre-push ref updates."""
    changed: set[str] = set()
    parsed_any = False

    for raw in stdin_lines:
        parts = raw.strip().split()
        if len(parts) != 4:
            continue
        parsed_any = True
        _local_ref, local_sha, _remote_ref, remote_sha = parts
        if local_sha == ZERO_SHA:
            continue  # branch deletion

        if remote_sha == ZERO_SHA:
            diff_range = f"origin/main..{local_sha}"
        else:
            diff_range = f"{remote_sha}..{local_sha}"

        proc = subprocess.run(
            ["git", "-C", str(repo_root), "diff", "--name-only", diff_range],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            # Fallback if origin/main doesn't exist yet
            proc = subprocess.run(
                ["git", "-C", str(repo_root), "show", "--pretty=format:", "--name-only", local_sha],
                capture_output=True,
                text=True,
            )
        for line in (proc.stdout or "").splitlines():
            cleaned = line.strip()
            if cleaned:
                changed.add(cleaned)

    if not parsed_any:
        # Direct CLI invocation without git stdin: compare HEAD against @{u} or HEAD~1
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "diff", "--name-only", "@{u}..HEAD"],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            proc = subprocess.run(
                ["git", "-C", str(repo_root), "diff", "--name-only", "HEAD~1..HEAD"],
                capture_output=True,
                text=True,
            )
        for line in (proc.stdout or "").splitlines():
            cleaned = line.strip()
            if cleaned:
                changed.add(cleaned)

    return sorted(changed)


def restart_scarecrow_service(scarecrow_dir: Path, service_name: str = "scarecrow") -> int:
    """Restart the Scarecrow Railway service so Hermes refreshes its ALPR MCP SSE session."""
    railway_bin = shutil.which("railway")
    if not railway_bin:
        print("❌ Railway CLI (`railway`) not found in PATH.", file=sys.stderr)
        return 1
    if not scarecrow_dir.is_dir():
        print(f"❌ Scarecrow directory not found: {scarecrow_dir}", file=sys.stderr)
        return 1

    cmd = [railway_bin, "service", "restart", "-s", service_name, "-y"]
    print(f"🔄 Restarting Railway service '{service_name}' from {scarecrow_dir}...")
    proc = subprocess.run(cmd, cwd=str(scarecrow_dir))
    if proc.returncode == 0:
        print("✅ Scarecrow restart requested — Hermes will re-discover live ALPR MCP tools on boot.")
    return proc.returncode


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    default_scarecrow_dir = repo_root.parent / "evie-scarecrow"

    parser = argparse.ArgumentParser(description="Validate ALPR MCP contract and sync Scarecrow.")
    parser.add_argument(
        "--pre-push",
        action="store_true",
        help="Git pre-push hook mode: only run when alpr_mcp_server.py changed in the push.",
    )
    parser.add_argument(
        "--restart-scarecrow",
        action="store_true",
        help="Restart the `scarecrow` Railway service so it refreshes its ALPR MCP tool list.",
    )
    parser.add_argument(
        "--scarecrow-dir",
        type=Path,
        default=default_scarecrow_dir,
        help=f"Path to evie-scarecrow workspace (default: {default_scarecrow_dir})",
    )
    args = parser.parse_args(argv)

    if args.restart_scarecrow:
        return restart_scarecrow_service(args.scarecrow_dir)

    if args.pre_push:
        stdin_lines = sys.stdin.read().splitlines() if not sys.stdin.isatty() else []
        changed_files = get_pushed_changed_files(repo_root, stdin_lines)
        if MCP_REL_PATH not in changed_files:
            return 0

    mcp_file = repo_root / MCP_REL_PATH
    tool_names, errors = validate_mcp_contract(mcp_file)
    if errors:
        print("❌ ALPR MCP contract check failed:", file=sys.stderr)
        for err in errors:
            print(f"   - {err}", file=sys.stderr)
        return 1

    print(f"✅ ALPR MCP contract OK ({len(tool_names)} tools): {', '.join(tool_names)}")
    if args.pre_push:
        print(
            "\n🔁 Heads up: `alpr_mcp_server.py` changed in this push.\n"
            "   Once Railway finishes deploying ALPR, refresh Scarecrow's live MCP session with:\n"
            "     python3 scripts/check_mcp_sync.py --restart-scarecrow\n"
            "   (or: cd ~/workspace/evie-scarecrow && railway service restart -s scarecrow -y)\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
