import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
            patch("sys.stdin", io.StringIO("")),
            patch("sys.stdout", stdout),
        ):
            rc = check_mcp_sync.main(["--pre-push"])
        self.assertEqual(rc, 0)
        self.assertEqual(stdout.getvalue(), "")

    def test_pre_push_mode_prints_scarecrow_restart_reminder_when_mcp_changed(self):
        stdout = io.StringIO()
        with (
            patch.object(check_mcp_sync, "get_pushed_changed_files", return_value=["alpr_mcp_server.py"]),
            patch("sys.stdin", io.StringIO("")),
            patch("sys.stdout", stdout),
        ):
            rc = check_mcp_sync.main(["--pre-push"])
        self.assertEqual(rc, 0)
        out = stdout.getvalue()
        self.assertIn("ALPR MCP contract OK", out)
        self.assertIn("--restart-scarecrow", out)
        self.assertIn("railway service restart -s scarecrow -y", out)


if __name__ == "__main__":
    unittest.main()
