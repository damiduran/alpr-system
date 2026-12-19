import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import alpr_mcp_server
from scripts import check_mcp_sync


class TestMcpSelfDescribingContract(unittest.TestCase):
    def test_alpr_mcp_server_passes_self_describing_contract(self):
        mcp_file = Path(alpr_mcp_server.__file__).resolve()
        tool_names, errors = check_mcp_sync.validate_mcp_contract(mcp_file)

        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(tool_names), 8)
        for expected in (
            "query_vehicle_rego",
            "list_recent_detections",
            "search_vehicles",
            "get_vehicle_profile",
            "get_repeat_visitors",
            "get_vehicle_tags",
            "tag_vehicle",
            "remove_vehicle_tag",
        ):
            self.assertIn(expected, tool_names)

        # Ensure server-level instructions document all 5 tag categories + portal URL
        for token in (
            "AUTHORISED",
            "RESIDENT",
            "VISITOR_WARNING",
            "WATCHLIST",
            "BANNED",
            "tagged_by",
            "alpr.evergrand.info",
        ):
            self.assertIn(token, alpr_mcp_server.ALPR_MCP_INSTRUCTIONS)

    def test_contract_flags_missing_instructions_and_missing_tool_description(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_file = Path(tmpdir) / "alpr_mcp_server.py"
            bad_file.write_text(
                'from mcp.server import MCPServer\n'
                'server = MCPServer("Bad")\n'
                '@server.tool(name="mystery_tool")\n'
                'def mystery_tool():\n'
                '    return "ok"\n',
                encoding="utf-8",
            )
            tool_names, errors = check_mcp_sync.validate_mcp_contract(bad_file)
            self.assertEqual(tool_names, ["mystery_tool"])
            self.assertEqual(len(errors), 2)
            self.assertTrue(any("instructions" in e for e in errors))
            self.assertTrue(any("mystery_tool" in e for e in errors))

    def test_pre_push_mode_silent_when_mcp_unchanged(self):
        stdout = io.StringIO()
        with (
            patch.object(check_mcp_sync, "get_pushed_changed_files", return_value=["alpr_web/static/app.js"]),
            patch.object(check_mcp_sync, "spawn_detached_watcher") as mock_spawn,
            patch("sys.stdin", io.StringIO("")),
            patch("sys.stdout", stdout),
        ):
            rc = check_mcp_sync.main(["--pre-push"])
        self.assertEqual(rc, 0)
        self.assertEqual(stdout.getvalue(), "")
        mock_spawn.assert_not_called()

    def test_pre_push_mode_spawns_detached_watcher_when_mcp_changed(self):
        stdout = io.StringIO()
        push_line = "refs/heads/main abcdef1234567890abcdef1234567890abcdef12 refs/heads/main 1111111111111111111111111111111111111111\n"
        with (
            patch.object(check_mcp_sync, "get_pushed_changed_files", return_value=["alpr_mcp_server.py"]),
            patch.object(check_mcp_sync, "spawn_detached_watcher", return_value=42424) as mock_spawn,
            patch.dict(os.environ, {}, clear=False),
            patch("sys.stdin", io.StringIO(push_line)),
            patch("sys.stdout", stdout),
        ):
            os.environ.pop("SKIP_SCARECROW_AUTO_RESTART", None)
            rc = check_mcp_sync.main(["--pre-push"])
        self.assertEqual(rc, 0)
        out = stdout.getvalue()
        self.assertIn("ALPR MCP contract OK", out)
        self.assertIn("Auto-sync watcher started (pid=42424, commit=abcdef12)", out)
        mock_spawn.assert_called_once()
        self.assertEqual(mock_spawn.call_args.kwargs["commit_sha"], "abcdef1234567890abcdef1234567890abcdef12")

    def test_pre_push_mode_respects_skip_auto_restart_env_var(self):
        stdout = io.StringIO()
        with (
            patch.object(check_mcp_sync, "get_pushed_changed_files", return_value=["alpr_mcp_server.py"]),
            patch.object(check_mcp_sync, "spawn_detached_watcher") as mock_spawn,
            patch.dict(os.environ, {"SKIP_SCARECROW_AUTO_RESTART": "1"}),
            patch("sys.stdin", io.StringIO("")),
            patch("sys.stdout", stdout),
        ):
            rc = check_mcp_sync.main(["--pre-push"])
        self.assertEqual(rc, 0)
        mock_spawn.assert_not_called()
        self.assertIn("--restart-scarecrow", stdout.getvalue())

    def test_watcher_waits_for_deploy_success_then_restarts_scarecrow(self):
        sha = "9f0e71a6462bd47a84632b82f449478048ccdbfb"
        states = iter([
            [{"id": "dep-1", "status": "BUILDING", "meta": {"commitHash": sha}}],
            [{"id": "dep-1", "status": "DEPLOYING", "meta": {"commitHash": sha}}],
            [{"id": "dep-1", "status": "SUCCESS", "meta": {"commitHash": sha}}],
        ])
        clock = {"t": 0.0}

        def fake_sleep(secs: float) -> None:
            clock["t"] += secs

        restart_mock = MagicMock(return_value=0)

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "sync.log"
            rc = check_mcp_sync.watch_deploy_and_restart_scarecrow(
                repo_root=Path(tmpdir),
                scarecrow_dir=Path(tmpdir),
                commit_sha=sha,
                log_file=log_path,
                initial_delay_s=0.0,
                poll_interval_s=1.0,
                settle_delay_s=0.0,
                sleep_fn=fake_sleep,
                monotonic_fn=lambda: clock["t"],
                fetch_deployments_fn=lambda _root: next(states),
                check_remote_fn=lambda _root, _sha: True,
                restart_fn=restart_mock,
            )
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(rc, 0)
        restart_mock.assert_called_once()
        self.assertIn("-> BUILDING", log_text)
        self.assertIn("-> DEPLOYING", log_text)
        self.assertIn("-> SUCCESS", log_text)

    def test_watcher_aborts_without_restart_on_failed_deploy(self):
        sha = "deadbeef1234567890abcdef1234567890abcdef"
        restart_mock = MagicMock(return_value=0)

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "sync.log"
            rc = check_mcp_sync.watch_deploy_and_restart_scarecrow(
                repo_root=Path(tmpdir),
                scarecrow_dir=Path(tmpdir),
                commit_sha=sha,
                log_file=log_path,
                initial_delay_s=0.0,
                poll_interval_s=1.0,
                settle_delay_s=0.0,
                sleep_fn=lambda _s: None,
                monotonic_fn=lambda: 0.0,
                fetch_deployments_fn=lambda _root: [{"id": "dep-bad", "status": "FAILED", "meta": {"commitHash": sha}}],
                check_remote_fn=lambda _root, _sha: True,
                restart_fn=restart_mock,
            )
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(rc, 1)
        restart_mock.assert_not_called()
        self.assertIn("not restarting Scarecrow", log_text)

    def test_watcher_aborts_cleanly_if_push_never_reached_origin(self):
        restart_mock = MagicMock(return_value=0)
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "sync.log"
            rc = check_mcp_sync.watch_deploy_and_restart_scarecrow(
                repo_root=Path(tmpdir),
                scarecrow_dir=Path(tmpdir),
                commit_sha="0123456789abcdef0123456789abcdef01234567",
                log_file=log_path,
                initial_delay_s=0.0,
                sleep_fn=lambda _s: None,
                check_remote_fn=lambda _root, _sha: False,
                restart_fn=restart_mock,
            )
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(rc, 0)
        restart_mock.assert_not_called()
        self.assertIn("did not land on origin/main", log_text)


    def test_watcher_follows_newer_deployment_when_superseded(self):
        old_sha = "9f0e71a6462bd47a84632b82f449478048ccdbfb"
        new_sha = "34e1abd1234567890abcdef1234567890abcdef1"
        restart_mock = MagicMock(return_value=0)

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "sync.log"
            rc = check_mcp_sync.watch_deploy_and_restart_scarecrow(
                repo_root=Path(tmpdir),
                scarecrow_dir=Path(tmpdir),
                commit_sha=old_sha,
                log_file=log_path,
                initial_delay_s=0.0,
                poll_interval_s=1.0,
                settle_delay_s=0.0,
                sleep_fn=lambda _s: None,
                monotonic_fn=lambda: 0.0,
                fetch_deployments_fn=lambda _root: [
                    {"id": "dep-new", "status": "SUCCESS", "meta": {"commitHash": new_sha}},
                    {"id": "dep-old", "status": "REMOVED", "meta": {"commitHash": old_sha}},
                ],
                check_remote_fn=lambda _root, _sha: True,
                restart_fn=restart_mock,
            )
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(rc, 0)
        restart_mock.assert_called_once()
        self.assertIn("superseded by newer deploy", log_text)


if __name__ == "__main__":
    unittest.main()
