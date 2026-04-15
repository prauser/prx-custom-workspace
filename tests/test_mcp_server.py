"""Tests for scripts/mcp_server.py"""

from __future__ import annotations

import sys
import subprocess
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Add project root to path so we can import scripts package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scripts.mcp_server as mcp_server
from scripts.mcp_server import (
    list_tools,
    tool_help,
    _is_pip_installed,
    _run_help,
    _extract_first_description_line,
    _get_tool_description,
    _check_tool_installed,
    _BEHAVIORAL_INSTRUCTIONS,
    _FALLBACK_DESCRIPTIONS,
)


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures / helpers
# ─────────────────────────────────────────────────────────────────────────────

MINIMAL_CONFIG = {
    "meta": {"stage": "wsl"},
    "tools": {
        "jira-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/jira-tools",
            "entry_point": "jira-tools",
            "requires_env": ["ATLASSIAN_URL", "ATLASSIAN_USER", "ATLASSIAN_TOKEN"],
            "env_guide": "https://id.atlassian.com/manage-profile/security/api-tokens",
        },
        "slack-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/slack-tools",
            "entry_point": "slack-tools",
            "requires_env": ["SLACK_BOT_TOKEN", "SLACK_USER_TOKEN"],
            "optional_env": ["SLACK_APP_TOKEN"],
            "env_guide": "Slack App 관리자에게 토큰 요청",
        },
        "agentlens": {
            "category": "core",
            "type": "python-lib",
            "path": "/tmp/agentlens",
            "entry_point": "alens",
            "requires_env": [],
        },
        "s3-tools": {
            "category": "optional",
            "type": "python-cli",
            "path": "/tmp/s3-tools",
            "entry_point": "s3",
            "requires_env": ["MINIO_ACCESS_KEY", "MINIO_SECRET_KEY"],
            "env_guide": "MinIO 관리자에게 자격증명 요청",
        },
    },
}


def _make_completed(returncode=0, stdout="", stderr=""):
    result = MagicMock()
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


# ─────────────────────────────────────────────────────────────────────────────
# _is_pip_installed
# ─────────────────────────────────────────────────────────────────────────────

class TestIsPipInstalled:
    def test_returns_true_when_returncode_zero(self):
        with patch("subprocess.run", return_value=_make_completed(returncode=0)):
            assert _is_pip_installed("some-tool") is True

    def test_returns_false_when_returncode_nonzero(self):
        with patch("subprocess.run", return_value=_make_completed(returncode=1)):
            assert _is_pip_installed("some-tool") is False

    def test_returns_false_on_exception(self):
        with patch("subprocess.run", side_effect=Exception("boom")):
            assert _is_pip_installed("some-tool") is False


# ─────────────────────────────────────────────────────────────────────────────
# _run_help
# ─────────────────────────────────────────────────────────────────────────────

class TestRunHelp:
    def test_returns_stdout_on_success(self):
        with patch("subprocess.run", return_value=_make_completed(stdout="Usage: tool [options]")):
            result = _run_help(["tool", "--help"])
        assert result == "Usage: tool [options]"

    def test_returns_stderr_when_stdout_empty(self):
        with patch("subprocess.run", return_value=_make_completed(stdout="", stderr="some error help")):
            result = _run_help(["tool", "--help"])
        assert result == "some error help"

    def test_returns_none_on_exception(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["tool"], 5)):
            result = _run_help(["tool", "--help"])
        assert result is None

    def test_returns_none_when_both_outputs_empty(self):
        with patch("subprocess.run", return_value=_make_completed(stdout="", stderr="")):
            result = _run_help(["tool", "--help"])
        assert result is None


# ─────────────────────────────────────────────────────────────────────────────
# _extract_first_description_line
# ─────────────────────────────────────────────────────────────────────────────

class TestExtractFirstDescriptionLine:
    def test_extracts_line_after_usage(self):
        help_text = "Usage: tool [OPTIONS]\n\n  A great tool for doing things.\n\nOptions:\n  --help"
        result = _extract_first_description_line(help_text)
        assert result == "A great tool for doing things."

    def test_skips_empty_lines(self):
        help_text = "\n\n  The description.\n"
        result = _extract_first_description_line(help_text)
        assert result == "The description."

    def test_skips_options_header(self):
        help_text = "Options:\n  --help  Show help\n  Actual description"
        result = _extract_first_description_line(help_text)
        # Should skip 'Options:' and '--help' lines
        assert result == "Actual description"

    def test_returns_none_for_empty_string(self):
        result = _extract_first_description_line("")
        assert result is None

    def test_returns_none_when_only_headers(self):
        result = _extract_first_description_line("Usage:\nOptions:\nCommands:")
        assert result is None


# ─────────────────────────────────────────────────────────────────────────────
# list_tools
# ─────────────────────────────────────────────────────────────────────────────

class TestListTools:
    def _call_list_tools(self, pip_installed=True, ep_available=True):
        """Helper to call list_tools with mocked dependencies."""
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             patch.object(mcp_server, "_check_tool_installed", return_value=(pip_installed, ep_available)), \
             patch.object(mcp_server, "_get_tool_description", return_value="A test description"):
            return list_tools()

    def test_returns_string(self):
        result = self._call_list_tools()
        assert isinstance(result, str)

    def test_contains_tool_names(self):
        result = self._call_list_tools()
        assert "jira-tools" in result
        assert "slack-tools" in result
        assert "agentlens" in result
        assert "s3-tools" in result

    def test_installed_tool_shows_installed_status(self):
        result = self._call_list_tools(pip_installed=True, ep_available=True)
        assert "[installed]" in result

    def test_not_installed_tool_shows_not_installed_status(self):
        result = self._call_list_tools(pip_installed=False, ep_available=False)
        assert "[not installed]" in result

    def test_includes_behavioral_instructions(self):
        result = self._call_list_tools()
        # Key phrases from _BEHAVIORAL_INSTRUCTIONS
        assert "tool_help" in result
        assert "bash" in result
        assert "do not install" in result

    def test_starts_with_header(self):
        result = self._call_list_tools()
        assert result.startswith("Available workspace tools:")

    def test_empty_config_returns_no_tools_message(self):
        with patch.object(mcp_server, "_load_workspace_config", return_value={}):
            result = list_tools()
        assert "No tools configured" in result
        assert _BEHAVIORAL_INSTRUCTIONS in result

    def test_mixed_install_status(self):
        """Tools should individually report installed/not installed."""
        call_count = [0]

        def mock_check(name, ep):
            call_count[0] += 1
            # First tool installed, rest not
            return (call_count[0] == 1, call_count[0] == 1)

        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             patch.object(mcp_server, "_check_tool_installed", side_effect=mock_check), \
             patch.object(mcp_server, "_get_tool_description", return_value="desc"):
            result = list_tools()

        assert "[installed]" in result
        assert "[not installed]" in result


# ─────────────────────────────────────────────────────────────────────────────
# tool_help
# ─────────────────────────────────────────────────────────────────────────────

class TestToolHelp:
    def _patch_installed(self, tool_name="jira-tools", pip_ok=True, ep_ok=True):
        """Context manager patch for _check_tool_installed."""
        return patch.object(mcp_server, "_check_tool_installed", return_value=(pip_ok, ep_ok))

    def test_returns_help_text_for_installed_tool(self):
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value="Usage: jira-tools [OPTIONS]"), \
             patch("scripts.check_env.check_env", return_value={"tools": {"jira-tools": {"missing_required": []}}, "all_ok": True}):
            result = tool_help("jira-tools")
        assert "Usage: jira-tools" in result

    def test_not_installed_returns_error_message(self):
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             patch.object(mcp_server, "_check_tool_installed", return_value=(False, False)):
            result = tool_help("jira-tools")
        assert "not installed" in result
        assert "setup.sh" in result
        assert "jira-tools" in result

    def test_unknown_tool_returns_error_message(self):
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG):
            result = tool_help("totally-unknown-tool")
        assert "not installed" in result
        assert "totally-unknown-tool" in result

    def test_missing_env_vars_shows_warning(self):
        env_result = {
            "tools": {
                "jira-tools": {
                    "missing_required": ["ATLASSIAN_TOKEN"],
                    "missing_optional": [],
                }
            },
            "all_ok": False,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value="Usage: jira-tools [OPTIONS]"), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools")
        assert "Missing required environment variables" in result
        assert "ATLASSIAN_TOKEN" in result
        assert "Ask the user to configure" in result

    def test_missing_env_vars_includes_env_guide(self):
        env_result = {
            "tools": {
                "jira-tools": {
                    "missing_required": ["ATLASSIAN_TOKEN"],
                    "missing_optional": [],
                }
            },
            "all_ok": False,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value="Usage: jira-tools [OPTIONS]"), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools")
        # env_guide from MINIMAL_CONFIG for jira-tools
        assert "id.atlassian.com" in result

    def test_all_env_vars_set_no_warning(self):
        env_result = {
            "tools": {
                "jira-tools": {
                    "missing_required": [],
                    "missing_optional": [],
                }
            },
            "all_ok": True,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value="Usage: jira-tools [OPTIONS]"), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools")
        assert "Missing required" not in result

    def test_subcommand_format_calls_subcommand_help(self):
        """tool_help("jira-tools create") should call jira-tools create --help."""
        captured_cmds = []

        def capture_run_help(cmd):
            captured_cmds.append(cmd)
            return "Usage: jira-tools create [OPTIONS]"

        env_result = {
            "tools": {
                "jira-tools": {"missing_required": [], "missing_optional": []}
            },
            "all_ok": True,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", side_effect=capture_run_help), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools create")

        assert len(captured_cmds) == 1
        cmd = captured_cmds[0]
        assert "jira-tools" in cmd[0]
        assert "create" in cmd
        assert "--help" in cmd

    def test_destructive_command_warning_appended(self):
        help_text = "Usage: tool [OPTIONS]\n\nCommands:\n  delete  Remove an item"
        env_result = {
            "tools": {
                "jira-tools": {"missing_required": [], "missing_optional": []}
            },
            "all_ok": True,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value=help_text), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools")
        assert "Destructive commands" in result
        assert "confirm with user" in result

    def test_no_destructive_warning_when_no_dangerous_subcommands(self):
        help_text = "Usage: jira-tools [OPTIONS]\n\nCommands:\n  search  Find issues"
        env_result = {
            "tools": {
                "jira-tools": {"missing_required": [], "missing_optional": []}
            },
            "all_ok": True,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value=help_text), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools")
        assert "Destructive commands" not in result

    def test_no_help_output_shows_fallback_message(self):
        env_result = {
            "tools": {
                "jira-tools": {"missing_required": [], "missing_optional": []}
            },
            "all_ok": True,
        }
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             self._patch_installed(pip_ok=True, ep_ok=True), \
             patch.object(mcp_server, "_run_help", return_value=None), \
             patch.object(mcp_server, "check_env", return_value=env_result):
            result = tool_help("jira-tools")
        assert "No help output" in result

    def test_tool_only_in_config_not_pip_installed(self):
        """Tool exists in workspace.yaml but pip show returns non-zero."""
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             patch.object(mcp_server, "_check_tool_installed", return_value=(False, False)):
            result = tool_help("slack-tools")
        assert "not installed" in result
        assert "slack-tools" in result

    def test_install_hint_uses_tool_name(self):
        with patch.object(mcp_server, "_load_workspace_config", return_value=MINIMAL_CONFIG), \
             patch.object(mcp_server, "_check_tool_installed", return_value=(False, False)):
            result = tool_help("s3-tools")
        assert "--only s3-tools" in result


# ─────────────────────────────────────────────────────────────────────────────
# _get_tool_description
# ─────────────────────────────────────────────────────────────────────────────

class TestGetToolDescription:
    def test_uses_fallback_when_tool_not_installed(self):
        desc = _get_tool_description("jira-tools", "jira-tools", installed=False)
        assert desc == _FALLBACK_DESCRIPTIONS["jira-tools"]

    def test_uses_fallback_for_unknown_tool_name(self):
        desc = _get_tool_description("mystery-tool", "mystery-tool", installed=False)
        assert "mystery-tool" in desc

    def test_uses_help_output_when_installed(self):
        import shutil as sh
        with patch("shutil.which", return_value="/usr/bin/jira-tools"), \
             patch.object(mcp_server, "_run_help", return_value="Usage: jira-tools\n\n  Manage Jira issues.\n\nOptions:"):
            desc = _get_tool_description("jira-tools", "jira-tools", installed=True)
        assert "Manage Jira issues" in desc

    def test_falls_back_when_help_extraction_fails(self):
        with patch("shutil.which", return_value="/usr/bin/jira-tools"), \
             patch.object(mcp_server, "_run_help", return_value=None):
            desc = _get_tool_description("jira-tools", "jira-tools", installed=True)
        assert desc == _FALLBACK_DESCRIPTIONS["jira-tools"]
