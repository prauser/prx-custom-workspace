"""Tests for scripts/setup_project.py"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from click.testing import CliRunner

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.setup_project import (
    add_project,
    remove_project,
    setup_hooks,
    generate_settings_json,
    cli,
    _WORKSPACE_PATH,
    _HOOKS_DIR,
)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers / Fixtures
# ─────────────────────────────────────────────────────────────────────────────


def _write_yaml(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "workspace.yaml"
    p.write_text(yaml.dump(data, allow_unicode=True, default_flow_style=False))
    return p


def _read_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


MINIMAL_CONFIG = {
    "meta": {"stage": "wsl", "created": "2026-04-08"},
    "tools": {
        "jira-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/jira-tools",
            "entry_point": "jira-tools",
        },
    },
    "projects": {
        "sandbox": {
            "path": "/home/user/sbx-work/sandbox",
            "tools": ["jira-tools"],
            "impl_logs": True,
        },
    },
}


def _minimal_config() -> dict:
    """Return a deep copy of MINIMAL_CONFIG."""
    import copy
    return copy.deepcopy(MINIMAL_CONFIG)


# ─────────────────────────────────────────────────────────────────────────────
# add_project
# ─────────────────────────────────────────────────────────────────────────────


class TestAddProject:
    def test_add_project_adds_to_config_and_saves(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        result = add_project(
            name="new-proj",
            path="/home/user/sbx-work/new-proj",
            tools=["jira-tools", "slack-tools"],
            config=config,
            config_path=yaml_file,
        )

        assert result["ok"] is True
        assert result["name"] == "new-proj"
        assert "new-proj" in result["message"]

        # Verify in-memory config
        assert "new-proj" in config["projects"]
        entry = config["projects"]["new-proj"]
        assert entry["path"] == "/home/user/sbx-work/new-proj"
        assert entry["tools"] == ["jira-tools", "slack-tools"]
        assert entry["impl_logs"] is True

        # Verify persisted YAML
        saved = _read_yaml(yaml_file)
        assert "new-proj" in saved["projects"]

    def test_add_project_creates_projects_key_if_missing(self, tmp_path):
        config = {"meta": {"stage": "wsl"}, "tools": {}}
        yaml_file = _write_yaml(tmp_path, config)

        result = add_project(
            name="alpha",
            path="/tmp/alpha",
            tools=[],
            config=config,
            config_path=yaml_file,
        )

        assert result["ok"] is True
        assert "projects" in config
        assert "alpha" in config["projects"]

    def test_add_project_duplicate_name_returns_error(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        result = add_project(
            name="sandbox",  # already exists
            path="/some/other/path",
            tools=[],
            config=config,
            config_path=yaml_file,
        )

        assert result["ok"] is False
        assert "sandbox" in result["message"]
        assert "already exists" in result["message"]

    def test_add_project_no_tools(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        result = add_project(
            name="empty-proj",
            path="/tmp/empty-proj",
            tools=[],
            config=config,
            config_path=yaml_file,
        )

        assert result["ok"] is True
        assert config["projects"]["empty-proj"]["tools"] == []


# ─────────────────────────────────────────────────────────────────────────────
# remove_project
# ─────────────────────────────────────────────────────────────────────────────


class TestRemoveProject:
    def test_remove_project_removes_from_config(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        result = remove_project(name="sandbox", config=config, config_path=yaml_file)

        assert result["ok"] is True
        assert result["name"] == "sandbox"
        assert "sandbox" not in config["projects"]

        saved = _read_yaml(yaml_file)
        assert "sandbox" not in (saved.get("projects") or {})

    def test_remove_project_missing_name_returns_error(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        result = remove_project(name="nonexistent", config=config, config_path=yaml_file)

        assert result["ok"] is False
        assert "nonexistent" in result["message"]
        assert "not found" in result["message"]

    def test_remove_project_does_not_delete_settings_json(self, tmp_path):
        config = _minimal_config()
        # Simulate existing settings.json in sandbox project
        sandbox_claude = tmp_path / "sandbox" / ".claude"
        sandbox_claude.mkdir(parents=True)
        settings_file = sandbox_claude / "settings.json"
        settings_file.write_text('{"hooks": {}}')

        yaml_file = _write_yaml(tmp_path, config)
        remove_project(name="sandbox", config=config, config_path=yaml_file)

        # File should still exist
        assert settings_file.exists()


# ─────────────────────────────────────────────────────────────────────────────
# generate_settings_json
# ─────────────────────────────────────────────────────────────────────────────


class TestGenerateSettingsJson:
    def test_generate_settings_json_native_mode(self):
        project = {
            "name": "sandbox",
            "path": "/home/user/sbx-work/sandbox",
            "tools": ["jira-tools"],
        }
        config = _minimal_config()

        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {"hook_mode": "native", "warnings": []}
            settings = generate_settings_json(project, config)

        assert "hooks" in settings
        hooks = settings["hooks"]

        # PreToolUse present with Agent matcher
        assert "PreToolUse" in hooks
        pre = hooks["PreToolUse"]
        assert len(pre) == 1
        assert pre[0]["matcher"] == "Agent"
        cmd = pre[0]["hooks"][0]["command"]
        assert cmd.startswith("bash ")
        assert "log-agent-usage.sh" in cmd
        assert "wsl" not in cmd

        # PostToolUse present with Write|Edit matcher
        assert "PostToolUse" in hooks
        post = hooks["PostToolUse"]
        assert len(post) == 1
        assert post[0]["matcher"] == "Write|Edit"
        post_cmd = post[0]["hooks"][0]["command"]
        assert "log-file-change.sh" in post_cmd
        assert "wsl" not in post_cmd

        # MCP server present
        assert "mcpServers" in settings
        mcp = settings["mcpServers"]["ovdr-workspace"]
        assert mcp["command"] == "python3"
        assert "mcp_server.py" in mcp["args"][0]
        assert "wsl" not in mcp["command"]

    def test_generate_settings_json_wsl_bridge_mode(self):
        project = {
            "name": "win-proj",
            "path": "D:\\repos\\win-proj",
            "tools": [],
        }
        config = _minimal_config()

        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {"hook_mode": "wsl-bridge", "warnings": []}
            settings = generate_settings_json(project, config)

        hooks = settings["hooks"]
        cmd = hooks["PreToolUse"][0]["hooks"][0]["command"]
        assert cmd.startswith("wsl bash ")
        assert "log-agent-usage.sh" in cmd

        post_cmd = hooks["PostToolUse"][0]["hooks"][0]["command"]
        assert post_cmd.startswith("wsl bash ")
        assert "log-file-change.sh" in post_cmd

        # MCP server uses wsl prefix
        mcp = settings["mcpServers"]["ovdr-workspace"]
        assert mcp["command"] == "wsl"
        assert mcp["args"][0] == "python3"
        assert "mcp_server.py" in mcp["args"][1]

    def test_generate_settings_json_hook_paths_absolute(self):
        project = {
            "name": "test",
            "path": "/home/user/test",
            "tools": [],
        }
        config = _minimal_config()

        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {"hook_mode": "native", "warnings": []}
            settings = generate_settings_json(project, config)

        cmd = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        # Should contain absolute path to the hooks directory
        assert str(_HOOKS_DIR) in cmd


# ─────────────────────────────────────────────────────────────────────────────
# setup_hooks
# ─────────────────────────────────────────────────────────────────────────────


class TestSetupHooks:
    def test_setup_hooks_creates_settings_json(self, tmp_path):
        project_dir = tmp_path / "myproject"
        project_dir.mkdir()

        config = {
            "projects": {
                "myproject": {
                    "path": str(project_dir),
                    "tools": [],
                    "impl_logs": True,
                }
            }
        }

        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {"hook_mode": "native", "warnings": []}
            result = setup_hooks("myproject", config)

        assert result["ok"] is True
        settings_file = project_dir / ".claude" / "settings.json"
        assert settings_file.exists()

        data = json.loads(settings_file.read_text())
        assert "hooks" in data

    def test_setup_hooks_missing_project_returns_error(self):
        config = {"projects": {}}
        result = setup_hooks("ghost-project", config)
        assert result["ok"] is False
        assert "ghost-project" in result["message"]

    def test_setup_hooks_returns_warnings_for_mnt_path(self, tmp_path):
        project_dir = tmp_path / "mnt_proj"
        project_dir.mkdir()

        config = {
            "projects": {
                "mnt_proj": {
                    "path": str(project_dir),
                    "tools": [],
                    "impl_logs": True,
                }
            }
        }

        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {
                "hook_mode": "native",
                "warnings": ["Performance warning for /mnt/ path"],
            }
            result = setup_hooks("mnt_proj", config)

        assert result["ok"] is True
        assert len(result["warnings"]) == 1
        assert "Performance warning" in result["warnings"][0]

    def test_setup_hooks_wsl_bridge_writes_correct_commands(self, tmp_path):
        project_dir = tmp_path / "winproj"
        project_dir.mkdir()

        config = {
            "projects": {
                "winproj": {
                    "path": str(project_dir),
                    "tools": [],
                    "impl_logs": True,
                }
            }
        }

        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {"hook_mode": "wsl-bridge", "warnings": []}
            result = setup_hooks("winproj", config)

        assert result["ok"] is True
        settings_file = project_dir / ".claude" / "settings.json"
        data = json.loads(settings_file.read_text())
        cmd = data["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        assert cmd.startswith("wsl bash ")


# ─────────────────────────────────────────────────────────────────────────────
# list_projects (CLI)
# ─────────────────────────────────────────────────────────────────────────────


class TestListProjects:
    def test_list_projects_shows_projects(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(yaml_file), "list"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        names = [p["name"] for p in data]
        assert "sandbox" in names

    def test_list_projects_empty(self, tmp_path):
        config = {"meta": {}, "tools": {}, "projects": {}}
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(yaml_file), "list"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data == []


# ─────────────────────────────────────────────────────────────────────────────
# CLI — add command
# ─────────────────────────────────────────────────────────────────────────────


class TestCliAdd:
    def test_cli_add_project(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(yaml_file), "add", "new-proj", "/tmp/new-proj", "--tools", "jira-tools,slack-tools"],
        )

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["name"] == "new-proj"

        saved = _read_yaml(yaml_file)
        assert "new-proj" in saved["projects"]

    def test_cli_add_duplicate_exits_nonzero(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(yaml_file), "add", "sandbox", "/tmp/sandbox"],
        )

        assert result.exit_code != 0
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_cli_add_no_tools_option(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(yaml_file), "add", "bare-proj", "/tmp/bare-proj"],
        )

        assert result.exit_code == 0
        saved = _read_yaml(yaml_file)
        assert saved["projects"]["bare-proj"]["tools"] == []


# ─────────────────────────────────────────────────────────────────────────────
# CLI — remove command
# ─────────────────────────────────────────────────────────────────────────────


class TestCliRemove:
    def test_cli_remove_project(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(yaml_file), "remove", "sandbox"],
        )

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True

        saved = _read_yaml(yaml_file)
        assert "sandbox" not in (saved.get("projects") or {})

    def test_cli_remove_nonexistent_exits_nonzero(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(yaml_file), "remove", "ghost"],
        )

        assert result.exit_code != 0
        data = json.loads(result.output)
        assert data["ok"] is False


# ─────────────────────────────────────────────────────────────────────────────
# CLI — setup command
# ─────────────────────────────────────────────────────────────────────────────


class TestCliSetup:
    def test_cli_setup_creates_settings_json(self, tmp_path):
        project_dir = tmp_path / "sandbox"
        project_dir.mkdir()

        config = {
            "meta": {},
            "tools": {},
            "projects": {
                "sandbox": {
                    "path": str(project_dir),
                    "tools": [],
                    "impl_logs": True,
                }
            },
        }
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        with patch("scripts.setup_project.detect_project_mode") as mock_detect:
            mock_detect.return_value = {"hook_mode": "native", "warnings": []}
            result = runner.invoke(
                cli,
                ["--config", str(yaml_file), "setup", "sandbox"],
            )

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True
        assert (project_dir / ".claude" / "settings.json").exists()

    def test_cli_setup_nonexistent_project_exits_nonzero(self, tmp_path):
        config = _minimal_config()
        yaml_file = _write_yaml(tmp_path, config)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(yaml_file), "setup", "ghost"],
        )

        assert result.exit_code != 0
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_cli_setup_missing_config_exits_nonzero(self, tmp_path):
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["--config", str(tmp_path / "nonexistent.yaml"), "setup", "sandbox"],
        )
        assert result.exit_code != 0
