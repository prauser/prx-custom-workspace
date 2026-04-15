"""Tests for scripts/check_env.py"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from click.testing import CliRunner

# Add project root to path so we can import scripts package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.check_env import (
    check_env,
    cli,
    find_env_file,
    load_dotenv_file,
    suggest_missing,
    _render_report,
)


# ─────────────────────────────────────────────────────────────────────────────
# Test fixtures / helpers
# ─────────────────────────────────────────────────────────────────────────────

MINIMAL_CONFIG = {
    "meta": {"stage": "wsl"},
    "tools": {
        "jira-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/jira-tools",
            "entry_point": "jira-tools",
            "requires_env": ["ATLASSIAN_URL", "ATLASSIAN_TOKEN"],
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
    },
}


def _write_workspace_yaml(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "workspace.yaml"
    p.write_text(yaml.dump(data, allow_unicode=True, default_flow_style=False))
    return p


# ─────────────────────────────────────────────────────────────────────────────
# check_env
# ─────────────────────────────────────────────────────────────────────────────

class TestCheckEnv:
    def test_all_vars_set_returns_all_ok_true(self, monkeypatch):
        monkeypatch.setenv("ATLASSIAN_URL", "https://example.atlassian.net")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "token123")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1")
        monkeypatch.setenv("SLACK_USER_TOKEN", "xoxp-1")
        monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-1")

        result = check_env(MINIMAL_CONFIG)

        assert result["all_ok"] is True
        assert result["tools"]["jira-tools"]["missing_required"] == []
        assert result["tools"]["slack-tools"]["missing_required"] == []

    def test_missing_required_returns_all_ok_false(self, monkeypatch):
        monkeypatch.delenv("ATLASSIAN_URL", raising=False)
        monkeypatch.delenv("ATLASSIAN_TOKEN", raising=False)
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1")
        monkeypatch.setenv("SLACK_USER_TOKEN", "xoxp-1")

        result = check_env(MINIMAL_CONFIG)

        assert result["all_ok"] is False
        assert "ATLASSIAN_URL" in result["tools"]["jira-tools"]["missing_required"]
        assert "ATLASSIAN_TOKEN" in result["tools"]["jira-tools"]["missing_required"]

    def test_missing_optional_does_not_affect_all_ok(self, monkeypatch):
        monkeypatch.setenv("ATLASSIAN_URL", "https://example.atlassian.net")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "token123")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1")
        monkeypatch.setenv("SLACK_USER_TOKEN", "xoxp-1")
        monkeypatch.delenv("SLACK_APP_TOKEN", raising=False)

        result = check_env(MINIMAL_CONFIG)

        assert result["all_ok"] is True
        assert "SLACK_APP_TOKEN" in result["tools"]["slack-tools"]["missing_optional"]
        # optional set status
        assert result["tools"]["slack-tools"]["optional"]["SLACK_APP_TOKEN"]["set"] is False

    def test_result_structure(self, monkeypatch):
        monkeypatch.setenv("ATLASSIAN_URL", "x")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "x")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
        monkeypatch.setenv("SLACK_USER_TOKEN", "x")

        result = check_env(MINIMAL_CONFIG)

        assert "env_file" in result
        assert "tools" in result
        assert "all_ok" in result
        for tool_name in ("jira-tools", "slack-tools"):
            tool = result["tools"][tool_name]
            assert "required" in tool
            assert "optional" in tool
            assert "missing_required" in tool
            assert "missing_optional" in tool

    def test_set_var_has_set_true(self, monkeypatch):
        monkeypatch.setenv("ATLASSIAN_URL", "https://example.atlassian.net")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "tok")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1")
        monkeypatch.setenv("SLACK_USER_TOKEN", "xoxp-1")

        result = check_env(MINIMAL_CONFIG)
        assert result["tools"]["jira-tools"]["required"]["ATLASSIAN_URL"]["set"] is True

    def test_unset_var_has_set_false(self, monkeypatch):
        monkeypatch.delenv("ATLASSIAN_URL", raising=False)
        monkeypatch.setenv("ATLASSIAN_TOKEN", "tok")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1")
        monkeypatch.setenv("SLACK_USER_TOKEN", "xoxp-1")

        result = check_env(MINIMAL_CONFIG)
        assert result["tools"]["jira-tools"]["required"]["ATLASSIAN_URL"]["set"] is False

    def test_tool_with_no_env_vars(self, monkeypatch):
        # agentlens has requires_env: []
        result = check_env(MINIMAL_CONFIG)
        agentlens = result["tools"]["agentlens"]
        assert agentlens["required"] == {}
        assert agentlens["optional"] == {}
        assert agentlens["missing_required"] == []
        assert agentlens["missing_optional"] == []

    def test_empty_tools(self):
        config = {"meta": {}, "tools": {}}
        result = check_env(config)
        assert result["all_ok"] is True
        assert result["tools"] == {}


# ─────────────────────────────────────────────────────────────────────────────
# find_env_file
# ─────────────────────────────────────────────────────────────────────────────

class TestFindEnvFile:
    def test_finds_project_root_env(self, tmp_path, monkeypatch):
        # Patch _DEFAULT_CONFIG_PATH to point inside tmp_path
        env_file = tmp_path / ".env"
        env_file.write_text("KEY=value\n")

        import scripts.check_env as ce
        original = ce._DEFAULT_CONFIG_PATH
        monkeypatch.setattr(
            ce,
            "_DEFAULT_CONFIG_PATH",
            tmp_path / "workspace.yaml",
        )

        result = find_env_file()
        assert result == env_file

        monkeypatch.setattr(ce, "_DEFAULT_CONFIG_PATH", original)

    def test_finds_home_env_when_no_project_env(self, tmp_path, monkeypatch):
        # Create a fake home dir with .env; ensure project root has no .env
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        home_env = fake_home / ".env"
        home_env.write_text("HOME_KEY=home_value\n")

        no_env_dir = tmp_path / "project"
        no_env_dir.mkdir()

        import scripts.check_env as ce
        monkeypatch.setattr(
            ce,
            "_DEFAULT_CONFIG_PATH",
            no_env_dir / "workspace.yaml",
        )

        with patch("scripts.check_env.Path") as mock_path_cls:
            # We need to only patch Path.home() while keeping rest functional
            pass

        # Use a more targeted approach: patch Path.home directly
        with patch.object(Path, "home", return_value=fake_home):
            result = find_env_file()

        assert result == home_env

    def test_returns_none_when_no_env_file(self, tmp_path, monkeypatch):
        no_env_dir = tmp_path / "project"
        no_env_dir.mkdir()
        fake_home = tmp_path / "home_no_env"
        fake_home.mkdir()
        # No .env in either location

        import scripts.check_env as ce
        monkeypatch.setattr(
            ce,
            "_DEFAULT_CONFIG_PATH",
            no_env_dir / "workspace.yaml",
        )

        with patch.object(Path, "home", return_value=fake_home):
            result = find_env_file()

        assert result is None


# ─────────────────────────────────────────────────────────────────────────────
# load_dotenv_file
# ─────────────────────────────────────────────────────────────────────────────

class TestLoadDotenvFile:
    def test_parses_key_value(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("MY_KEY=my_value\nANOTHER=123\n")

        # Ensure clean state
        monkeypatch.delenv("MY_KEY", raising=False)
        monkeypatch.delenv("ANOTHER", raising=False)

        loaded = load_dotenv_file(env_file)

        assert loaded["MY_KEY"] == "my_value"
        assert loaded["ANOTHER"] == "123"
        assert os.environ.get("MY_KEY") == "my_value"
        assert os.environ.get("ANOTHER") == "123"

    def test_skips_comments(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("# This is a comment\nREAL_KEY=real_value\n")

        monkeypatch.delenv("REAL_KEY", raising=False)

        loaded = load_dotenv_file(env_file)

        assert "REAL_KEY" in loaded
        assert len(loaded) == 1

    def test_skips_empty_lines(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("\n\nVALID=yes\n\n")

        monkeypatch.delenv("VALID", raising=False)

        loaded = load_dotenv_file(env_file)

        assert "VALID" in loaded
        assert len(loaded) == 1

    def test_handles_double_quoted_values(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text('QUOTED="hello world"\n')

        monkeypatch.delenv("QUOTED", raising=False)

        loaded = load_dotenv_file(env_file)

        assert loaded["QUOTED"] == "hello world"

    def test_handles_single_quoted_values(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("SINGLE='my value'\n")

        monkeypatch.delenv("SINGLE", raising=False)

        loaded = load_dotenv_file(env_file)

        assert loaded["SINGLE"] == "my value"

    def test_sets_in_os_environ(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("ENV_TEST_VAR=set_by_dotenv\n")

        monkeypatch.delenv("ENV_TEST_VAR", raising=False)

        load_dotenv_file(env_file)

        assert os.environ.get("ENV_TEST_VAR") == "set_by_dotenv"

    def test_returns_loaded_dict(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("A=1\nB=2\n# comment\n\nC=3\n")

        for v in ("A", "B", "C"):
            monkeypatch.delenv(v, raising=False)

        loaded = load_dotenv_file(env_file)

        assert set(loaded.keys()) == {"A", "B", "C"}
        assert loaded == {"A": "1", "B": "2", "C": "3"}

    def test_comment_mid_file_skipped(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("FIRST=1\n# skip me\nSECOND=2\n")

        for v in ("FIRST", "SECOND"):
            monkeypatch.delenv(v, raising=False)

        loaded = load_dotenv_file(env_file)

        assert "FIRST" in loaded
        assert "SECOND" in loaded


# ─────────────────────────────────────────────────────────────────────────────
# suggest_missing
# ─────────────────────────────────────────────────────────────────────────────

class TestSuggestMissing:
    def test_format_with_env_guide(self):
        missing = ["ATLASSIAN_TOKEN"]
        result = suggest_missing(missing, MINIMAL_CONFIG)

        assert "ATLASSIAN_TOKEN" in result
        assert "jira-tools" in result
        assert "https://id.atlassian.com/manage-profile/security/api-tokens" in result

    def test_format_shows_tool_name(self):
        missing = ["SLACK_BOT_TOKEN"]
        result = suggest_missing(missing, MINIMAL_CONFIG)

        assert "SLACK_BOT_TOKEN" in result
        assert "slack-tools" in result

    def test_multiple_missing_vars(self):
        missing = ["ATLASSIAN_URL", "ATLASSIAN_TOKEN"]
        result = suggest_missing(missing, MINIMAL_CONFIG)

        assert "ATLASSIAN_URL" in result
        assert "ATLASSIAN_TOKEN" in result

    def test_empty_missing_vars_returns_empty_string(self):
        result = suggest_missing([], MINIMAL_CONFIG)
        assert result == ""

    def test_unknown_var_shows_unknown_tool(self):
        missing = ["TOTALLY_UNKNOWN_VAR"]
        result = suggest_missing(missing, MINIMAL_CONFIG)

        assert "TOTALLY_UNKNOWN_VAR" in result
        assert "unknown" in result

    def test_var_with_guide_includes_get_it_from(self):
        missing = ["ATLASSIAN_TOKEN"]
        result = suggest_missing(missing, MINIMAL_CONFIG)

        lines = result.splitlines()
        guide_lines = [l for l in lines if "Get it from:" in l]
        assert len(guide_lines) >= 1

    def test_optional_env_var_also_found(self):
        missing = ["SLACK_APP_TOKEN"]
        result = suggest_missing(missing, MINIMAL_CONFIG)

        assert "SLACK_APP_TOKEN" in result
        assert "slack-tools" in result


# ─────────────────────────────────────────────────────────────────────────────
# _render_report
# ─────────────────────────────────────────────────────────────────────────────

class TestRenderReport:
    def _make_result(self, required_set: dict[str, bool], optional_set: dict[str, bool]) -> dict:
        """Helper to build a check_env result for a single tool."""
        required = {v: {"set": s} for v, s in required_set.items()}
        optional = {v: {"set": s} for v, s in optional_set.items()}
        missing_required = [v for v, s in required_set.items() if not s]
        missing_optional = [v for v, s in optional_set.items() if not s]
        all_ok = len(missing_required) == 0

        return {
            "env_file": None,
            "tools": {
                "test-tool": {
                    "required": required,
                    "optional": optional,
                    "missing_required": missing_required,
                    "missing_optional": missing_optional,
                }
            },
            "all_ok": all_ok,
        }

    def test_shows_checkmark_for_set_var(self):
        result = self._make_result({"MY_VAR": True}, {})
        report = _render_report(result, env_file_loaded=False)
        assert "\u2713 MY_VAR" in report

    def test_shows_cross_for_missing_required(self):
        result = self._make_result({"MY_VAR": False}, {})
        report = _render_report(result, env_file_loaded=False)
        assert "\u2717 MY_VAR" in report
        assert "required" in report

    def test_shows_circle_for_missing_optional(self):
        result = self._make_result({}, {"OPT_VAR": False})
        report = _render_report(result, env_file_loaded=False)
        assert "\u25cb OPT_VAR" in report
        assert "optional" in report

    def test_shows_env_file_loaded(self):
        result = {
            "env_file": "/tmp/.env",
            "tools": {},
            "all_ok": True,
        }
        report = _render_report(result, env_file_loaded=True)
        assert "/tmp/.env" in report
        assert "(loaded)" in report

    def test_shows_env_file_not_loaded(self):
        result = {
            "env_file": "/tmp/.env",
            "tools": {},
            "all_ok": True,
        }
        report = _render_report(result, env_file_loaded=False)
        assert "/tmp/.env" in report
        assert "not loaded" in report

    def test_shows_env_file_not_found_when_none(self):
        result = {"env_file": None, "tools": {}, "all_ok": True}
        report = _render_report(result, env_file_loaded=False)
        assert "not found" in report

    def test_all_ok_message(self):
        result = self._make_result({"MY_VAR": True}, {})
        report = _render_report(result, env_file_loaded=False)
        assert "All required" in report

    def test_not_all_ok_message(self):
        result = self._make_result({"MY_VAR": False}, {})
        report = _render_report(result, env_file_loaded=False)
        assert "missing" in report.lower()


# ─────────────────────────────────────────────────────────────────────────────
# CLI tests (CliRunner)
# ─────────────────────────────────────────────────────────────────────────────

class TestCLI:
    def _write_workspace(self, tmp_path: Path, config: dict) -> Path:
        return _write_workspace_yaml(tmp_path, config)

    def test_json_flag_outputs_valid_json(self, tmp_path, monkeypatch):
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)
        # Set all required vars
        monkeypatch.setenv("ATLASSIAN_URL", "x")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "x")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
        monkeypatch.setenv("SLACK_USER_TOKEN", "x")

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--json", "--no-load-env"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert "all_ok" in data
        assert "tools" in data

    def test_json_all_ok_true_when_all_set(self, tmp_path, monkeypatch):
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)
        monkeypatch.setenv("ATLASSIAN_URL", "x")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "x")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
        monkeypatch.setenv("SLACK_USER_TOKEN", "x")

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--json", "--no-load-env"])

        data = json.loads(result.output)
        assert data["all_ok"] is True

    def test_exit_code_nonzero_when_missing_vars(self, tmp_path, monkeypatch):
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)
        monkeypatch.delenv("ATLASSIAN_URL", raising=False)
        monkeypatch.delenv("ATLASSIAN_TOKEN", raising=False)
        monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
        monkeypatch.delenv("SLACK_USER_TOKEN", raising=False)

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--json", "--no-load-env"])

        # exit code 1 when not all_ok
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["all_ok"] is False

    def test_human_readable_default_output(self, tmp_path, monkeypatch):
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)
        monkeypatch.setenv("ATLASSIAN_URL", "x")
        monkeypatch.setenv("ATLASSIAN_TOKEN", "x")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
        monkeypatch.setenv("SLACK_USER_TOKEN", "x")

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--no-load-env"])

        assert result.exit_code == 0
        assert "Environment Variables Check" in result.output

    def test_no_load_env_skips_dotenv(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("ATLASSIAN_URL=from_file\n")
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)

        # Remove vars so they'd only appear if .env is loaded
        monkeypatch.delenv("ATLASSIAN_URL", raising=False)
        monkeypatch.delenv("ATLASSIAN_TOKEN", raising=False)
        monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
        monkeypatch.delenv("SLACK_USER_TOKEN", raising=False)

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--json", "--no-load-env"])

        data = json.loads(result.output)
        # ATLASSIAN_URL should be missing since we didn't load .env
        assert "ATLASSIAN_URL" in data["tools"]["jira-tools"]["missing_required"]

    def test_load_env_loads_dotenv_file(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text(
            "ATLASSIAN_URL=x\nATLASSIAN_TOKEN=x\n"
            "SLACK_BOT_TOKEN=x\nSLACK_USER_TOKEN=x\n"
        )
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)

        monkeypatch.delenv("ATLASSIAN_URL", raising=False)
        monkeypatch.delenv("ATLASSIAN_TOKEN", raising=False)
        monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
        monkeypatch.delenv("SLACK_USER_TOKEN", raising=False)

        import scripts.check_env as ce
        monkeypatch.setattr(ce, "_DEFAULT_CONFIG_PATH", tmp_path / "workspace.yaml")

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--json", "--load-env"])

        data = json.loads(result.output)
        assert data["all_ok"] is True

    def test_missing_config_file_exits_with_error(self, tmp_path):
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(tmp_path / "nope.yaml")])
        assert result.exit_code != 0

    def test_conflicting_flags_exits_with_error(self, tmp_path):
        p = self._write_workspace(tmp_path, MINIMAL_CONFIG)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "--load-env", "--no-load-env"])
        assert result.exit_code != 0
