#!/usr/bin/env python3
"""Local ALPR MCP self-describing contract check & automated Scarecrow sync watcher.

Zero-CI replacement for cross-repo GitHub Actions:
1. Validates via Python AST that `alpr_mcp_server.py` defines server `instructions`
   and a non-empty `description` for every `@server.tool(...)` so connected agents
   (like EVIE Scarecrow) can rely on live MCP schemas as the single source of truth.
2. In `--pre-push` mode, stays silent unless `alpr_mcp_server.py` is part of the
   pushed diff; when it changes, enforces the contract and spawns a detached
   background watcher (`--watch-commit <sha>`) so `git push` returns immediately.
   Set `SKIP_SCARECROW_AUTO_RESTART=1` to print the manual command without spawning.
3. In `--watch-commit <sha>` mode, waits for Railway to finish deploying that exact
   ALPR commit (`status == SUCCESS`), then automatically runs
   `railway service restart -s scarecrow -y` so Hermes refreshes its live MCP tools.
4. In `--restart-scarecrow` mode, restarts the `scarecrow` Railway service immediately.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ZERO_SHA = "0" * 40
MCP_REL_PATH = "alpr_mcp_server.py"
DEFAULT_WATCH_LOG = Path("/tmp/alpr_mcp_sync.log")
TERMINAL_FAILURE_STATUSES = {"FAILED", "CRASHED", "CANCELED", "CANCELLED"}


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


def parse_pushed_refs(stdin_lines: List[str]) -> List[Tuple[str, str, str, str]]:
    """Parse git pre-push stdin lines into `(local_ref, local_sha, remote_ref, remote_sha)` tuples."""
    refs: List[Tuple[str, str, str, str]] = []
    for raw in stdin_lines:
        parts = raw.strip().split()
        if len(parts) == 4:
            refs.append((parts[0], parts[1], parts[2], parts[3]))
    return refs


def get_pushed_changed_files(repo_root: Path, stdin_lines: List[str]) -> List[str]:
    """Determine files changed across git pre-push ref updates."""
    changed: set[str] = set()
    refs = parse_pushed_refs(stdin_lines)

    for _local_ref, local_sha, _remote_ref, remote_sha in refs:
        if local_sha == ZERO_SHA:
            continue  # branch deletion

        diff_range = f"origin/main..{local_sha}" if remote_sha == ZERO_SHA else f"{remote_sha}..{local_sha}"
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "diff", "--name-only", diff_range],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            proc = subprocess.run(
                ["git", "-C", str(repo_root), "show", "--pretty=format:", "--name-only", local_sha],
                capture_output=True,
                text=True,
            )
        for line in (proc.stdout or "").splitlines():
            cleaned = line.strip()
            if cleaned:
                changed.add(cleaned)

    if not refs:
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


def resolve_pushed_commit_sha(repo_root: Path, stdin_lines: List[str]) -> str:
    """Return the commit SHA being pushed (preferring `main`, falling back to `HEAD`)."""
    refs = parse_pushed_refs(stdin_lines)
    for local_ref, local_sha, remote_ref, _remote_sha in refs:
        if local_sha != ZERO_SHA and (remote_ref.endswith("/main") or local_ref.endswith("/main")):
            return local_sha
    for _local_ref, local_sha, _remote_ref, _remote_sha in refs:
        if local_sha != ZERO_SHA:
            return local_sha
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    return (proc.stdout or "").strip()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _append_log(log_file: Path, message: str) -> None:
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(f"[{_utc_now()}] {message}\n")
    except OSError:
        pass


def fetch_alpr_deployments(repo_root: Path, limit: int = 5) -> Optional[List[Dict[str, Any]]]:
    """Query recent Railway deployments for the linked ALPR service."""
    railway_bin = shutil.which("railway")
    if not railway_bin:
        return None
    proc = subprocess.run(
        [railway_bin, "deployment", "list", "--limit", str(limit), "--json"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
        return data if isinstance(data, list) else None
    except json.JSONDecodeError:
        return None


def is_commit_on_remote(repo_root: Path, commit_sha: str, branch: str = "main") -> Optional[bool]:
    """Check whether `commit_sha` (or an ancestor check via ls-remote) reached `origin/<branch>`."""
    if not commit_sha:
        return None
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-remote", "origin", f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    remote_sha = proc.stdout.strip().split()[0]
    if remote_sha.startswith(commit_sha) or commit_sha.startswith(remote_sha):
        return True
    # Also accept if remote_sha is a descendant of commit_sha (e.g., quick follow-up push)
    anc = subprocess.run(
        ["git", "-C", str(repo_root), "merge-base", "--is-ancestor", commit_sha, remote_sha],
        capture_output=True,
        text=True,
    )
    return anc.returncode == 0


def restart_scarecrow_service(
    scarecrow_dir: Path,
    service_name: str = "scarecrow",
    log_file: Optional[Path] = None,
) -> int:
    """Restart the Scarecrow Railway service so Hermes refreshes its ALPR MCP SSE session."""
    railway_bin = shutil.which("railway")
    if not railway_bin:
        msg = "Railway CLI (`railway`) not found in PATH."
        print(f"❌ {msg}", file=sys.stderr)
        if log_file:
            _append_log(log_file, f"ERROR: {msg}")
        return 1
    if not scarecrow_dir.is_dir():
        msg = f"Scarecrow directory not found: {scarecrow_dir}"
        print(f"❌ {msg}", file=sys.stderr)
        if log_file:
            _append_log(log_file, f"ERROR: {msg}")
        return 1

    cmd = [railway_bin, "service", "restart", "-s", service_name, "-y", "--json"]
    if log_file:
        _append_log(log_file, f"Executing: {' '.join(cmd)} (cwd={scarecrow_dir})")
    else:
        print(f"🔄 Restarting Railway service '{service_name}' from {scarecrow_dir}...")

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(scarecrow_dir),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=45,
        )
    except subprocess.TimeoutExpired:
        msg = "railway service restart timed out after 45s."
        if log_file:
            _append_log(log_file, f"ERROR: {msg}")
        else:
            print(f"❌ {msg}", file=sys.stderr)
        return 1

    if proc.returncode == 0:
        detail = (proc.stdout or "").strip()
        done_msg = f"Scarecrow restart requested ({detail or 'ok'}) — Hermes will re-discover live ALPR MCP tools on boot."
        if log_file:
            _append_log(log_file, f"SUCCESS: {done_msg}")
        else:
            print(f"✅ {done_msg}")
    else:
        err_detail = (proc.stderr or proc.stdout or "").strip()
        if log_file:
            _append_log(log_file, f"ERROR: railway service restart failed (rc={proc.returncode}): {err_detail}")
        else:
            print(f"❌ railway service restart failed (rc={proc.returncode}): {err_detail}", file=sys.stderr)
    return proc.returncode


def watch_deploy_and_restart_scarecrow(
    repo_root: Path,
    scarecrow_dir: Path,
    commit_sha: str,
    *,
    service_name: str = "scarecrow",
    log_file: Path = DEFAULT_WATCH_LOG,
    initial_delay_s: float = 10.0,
    poll_interval_s: float = 10.0,
    timeout_s: float = 360.0,
    settle_delay_s: float = 3.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    monotonic_fn: Callable[[], float] = time.monotonic,
    fetch_deployments_fn: Callable[[Path], Optional[List[Dict[str, Any]]]] = fetch_alpr_deployments,
    check_remote_fn: Callable[[Path, str], Optional[bool]] = is_commit_on_remote,
    restart_fn: Callable[[Path, str, Optional[Path]], int] = restart_scarecrow_service,
) -> int:
    """Wait for Railway to deploy `commit_sha` for ALPR, then restart Scarecrow automatically."""
    short_sha = commit_sha[:8]
    _append_log(log_file, f"START watch for ALPR commit {short_sha} (pid={os.getpid()})")

    if initial_delay_s > 0:
        sleep_fn(initial_delay_s)

    on_remote = check_remote_fn(repo_root, commit_sha)
    if on_remote is False:
        _append_log(log_file, f"ABORT: commit {short_sha} did not land on origin/main (push likely cancelled/rejected).")
        return 0

    deadline = monotonic_fn() + timeout_s
    last_status = ""
    not_seen_deadline = monotonic_fn() + min(120.0, timeout_s)

    while monotonic_fn() <= deadline:
        deployments = fetch_deployments_fn(repo_root)
        if deployments is None:
            _append_log(log_file, f"WARN: failed to query Railway deployments for {short_sha}; retrying...")
            sleep_fn(poll_interval_s)
            continue

        matched: Optional[Dict[str, Any]] = None
        for dep in deployments:
            dep_sha = str((dep.get("meta") or {}).get("commitHash") or "")
            if dep_sha and (dep_sha.startswith(commit_sha) or commit_sha.startswith(dep_sha)):
                matched = dep
                break

        if not matched:
            if monotonic_fn() > not_seen_deadline:
                _append_log(log_file, f"TIMEOUT: Railway never created a deployment for {short_sha}; skipping restart.")
                return 1
            sleep_fn(poll_interval_s)
            continue

        status = str(matched.get("status") or "").upper()
        dep_id = str(matched.get("id") or "")[:8]
        if status == "REMOVED" and deployments:
            latest = deployments[0]
            latest_id = str(latest.get("id") or "")[:8]
            latest_sha = str((latest.get("meta") or {}).get("commitHash") or "")[:8]
            if latest.get("id") != matched.get("id"):
                _append_log(
                    log_file,
                    f"ALPR deploy {dep_id} ({short_sha}) superseded by newer deploy {latest_id} ({latest_sha}); following latest.",
                )
                matched = latest
                dep_id = latest_id
                status = str(matched.get("status") or "").upper()
            else:
                _append_log(log_file, f"ABORT: ALPR deploy {dep_id} ({short_sha}) was REMOVED; not restarting Scarecrow.")
                return 1

        if status != last_status:
            _append_log(log_file, f"ALPR deploy {dep_id} ({short_sha}) -> {status}")
            last_status = status

        if status == "SUCCESS":
            if settle_delay_s > 0:
                sleep_fn(settle_delay_s)
            return restart_fn(scarecrow_dir, service_name, log_file)

        if status in TERMINAL_FAILURE_STATUSES:
            _append_log(log_file, f"ABORT: ALPR deploy {dep_id} ({short_sha}) ended with {status}; not restarting Scarecrow.")
            return 1

        sleep_fn(poll_interval_s)

    _append_log(log_file, f"TIMEOUT: ALPR deploy ({short_sha}) did not finish within {int(timeout_s)}s; skipping restart.")
    return 1


def spawn_detached_watcher(
    script_path: Path,
    commit_sha: str,
    scarecrow_dir: Path,
    log_file: Path = DEFAULT_WATCH_LOG,
) -> Optional[int]:
    """Launch `--watch-commit` completely detached so `git push` returns without blocking."""
    if not shutil.which("railway"):
        return None

    cmd = [
        sys.executable,
        str(script_path),
        "--watch-commit",
        commit_sha,
        "--scarecrow-dir",
        str(scarecrow_dir),
        "--log-file",
        str(log_file),
    ]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )
    return proc.pid


def main(argv: Optional[List[str]] = None) -> int:
    script_path = Path(__file__).resolve()
    repo_root = script_path.parent.parent
    default_scarecrow_dir = repo_root.parent / "evie-scarecrow"

    parser = argparse.ArgumentParser(description="Validate ALPR MCP contract and auto-sync Scarecrow.")
    parser.add_argument(
        "--pre-push",
        action="store_true",
        help="Git pre-push hook mode: only run when alpr_mcp_server.py changed in the push.",
    )
    parser.add_argument(
        "--restart-scarecrow",
        action="store_true",
        help="Restart the `scarecrow` Railway service immediately so it refreshes its ALPR MCP tool list.",
    )
    parser.add_argument(
        "--watch-commit",
        default="",
        help="Wait for Railway to finish deploying the given ALPR commit SHA, then restart Scarecrow.",
    )
    parser.add_argument(
        "--scarecrow-dir",
        type=Path,
        default=default_scarecrow_dir,
        help=f"Path to evie-scarecrow workspace (default: {default_scarecrow_dir})",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=DEFAULT_WATCH_LOG,
        help=f"Log file for detached watcher output (default: {DEFAULT_WATCH_LOG})",
    )
    args = parser.parse_args(argv)

    if args.restart_scarecrow:
        return restart_scarecrow_service(args.scarecrow_dir)

    if args.watch_commit:
        return watch_deploy_and_restart_scarecrow(
            repo_root=repo_root,
            scarecrow_dir=args.scarecrow_dir,
            commit_sha=args.watch_commit.strip(),
            log_file=args.log_file,
        )

    stdin_lines: List[str] = []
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
        skip_auto = os.environ.get("SKIP_SCARECROW_AUTO_RESTART", "").strip().lower() in ("1", "true", "yes")
        commit_sha = resolve_pushed_commit_sha(repo_root, stdin_lines)
        pid = None if (skip_auto or not commit_sha) else spawn_detached_watcher(
            script_path=script_path,
            commit_sha=commit_sha,
            scarecrow_dir=args.scarecrow_dir,
            log_file=args.log_file,
        )
        if pid is not None:
            print(
                f"🤖 Auto-sync watcher started (pid={pid}, commit={commit_sha[:8]}): "
                f"once Railway finishes deploying ALPR, Scarecrow will restart automatically.\n"
                f"   Log: {args.log_file}  (disable with SKIP_SCARECROW_AUTO_RESTART=1)"
            )
        else:
            print(
                "\n🔁 Heads up: `alpr_mcp_server.py` changed in this push.\n"
                "   Once Railway finishes deploying ALPR, refresh Scarecrow's live MCP session with:\n"
                "     python3 scripts/check_mcp_sync.py --restart-scarecrow\n"
                "   (or: cd ~/workspace/evie-scarecrow && railway service restart -s scarecrow -y)\n"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
