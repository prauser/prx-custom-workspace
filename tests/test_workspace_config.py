"""Tests for scripts/workspace_config.py"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

# Add project root to path so we can import scripts package
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.workspace_config import (
    cli,
    current_platform,
    detect_project_mode,
    list_projects,
    list_tools,
    load_config,
    save_config,
    validate_config,
)


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

MINIMAL_CONFIG = {
    "meta": {"stage": "wsl", "created": "2026-04-08"},
    "tools": {
        "jira-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/jira-tools",
            "entry_point": "jira-tools",
        },
        "s3-tools": {
            "category": "optional",
            "type": "python-cli",
            "path": "/tmp/s3-tools",
            "entry_point": "s3",
        },
    },
    "projects": {
        "sandbox": {
            "path": "/tmp/sandbox",
            "tools": ["jira-tools"],
        }
    },
}


def _write_yaml(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "workspace.yaml"
    p.write_text(yaml.dump(data, allow_unicode=True, default_flow_style=False))
    return p


# ─────────────────────────────────────────────────────────────────────────────
# load_config
# ─────────────────────────────────────────────────────────────────────────────

class TestLoadConfig:
    def test_loads_yaml(self, tmp_path):
        p = _write_yaml(tmp_path, MINIMAL_CONFIG)
        config = load_config(p)
        assert config["meta"]["stage"] == "wsl"
        assert "jira-tools" in config["tools"]

    def test_expands_tilde_in_path(self, tmp_path):
        data = {
            "meta": {"stage": "wsl"},
            "tools": {
                "mytool": {
                    "category": "core",
                    "type": "python-cli",
                    "path": "~/sbx-work/mytool",
                    "entry_point": "mytool",
                }
            },
        }
        p = _write_yaml(tmp_path, data)
        config = load_config(p)
        tool_path = config["tools"]["mytool"]["path"]
        assert not tool_path.startswith("~"), f"~ not expanded: {tool_path}"
        assert tool_path.startswith("/"), f"Expected absolute path, got: {tool_path}"

    def test_substitutes_env_var(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MY_TEST_VAR", "hello_world")
        data = {
            "meta": {"stage": "${MY_TEST_VAR}"},
            "tools": {},
        }
        p = _write_yaml(tmp_path, data)
        config = load_config(p)
        assert config["meta"]["stage"] == "hello_world"

    def test_leaves_unset_env_var_intact(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNSET_VAR_XYZ", raising=False)
        data = {
            "meta": {"stage": "${UNSET_VAR_XYZ}"},
            "tools": {},
        }
        p = _write_yaml(tmp_path, data)
        config = load_config(p)
        assert config["meta"]["stage"] == "${UNSET_VAR_XYZ}"

    def test_empty_yaml_returns_empty_dict(self, tmp_path):
        p = tmp_path / "workspace.yaml"
        p.write_text("")
        config = load_config(p)
        assert config == {}

    def test_file_not_found_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_config(tmp_path / "nonexistent.yaml")


# ─────────────────────────────────────────────────────────────────────────────
# save_config
# ─────────────────────────────────────────────────────────────────────────────

class TestSaveConfig:
    def test_roundtrip(self, tmp_path):
        p = tmp_path / "out.yaml"
        save_config(p, MINIMAL_CONFIG)
        loaded = load_config(p)
        assert loaded["meta"]["stage"] == MINIMAL_CONFIG["meta"]["stage"]
        assert set(loaded["tools"].keys()) == set(MINIMAL_CONFIG["tools"].keys())


# ─────────────────────────────────────────────────────────────────────────────
# validate_config
# ─────────────────────────────────────────────────────────────────────────────

class TestValidateConfig:
    def test_valid_config_no_errors(self, tmp_path):
        # Create paths so they exist on disk → no path warnings
        for tool_name in MINIMAL_CONFIG["tools"]:
            Path(f"/tmp/{tool_name}").mkdir(exist_ok=True)
        issues = validate_config(MINIMAL_CONFIG)
        errors = [i for i in issues if i.startswith("[ERROR]")]
        assert errors == [], f"Unexpected errors: {errors}"

    def test_missing_meta_key(self):
        config = {"tools": {}}
        issues = validate_config(config)
        assert any("meta" in i and "[ERROR]" in i for i in issues)

    def test_missing_tools_key(self):
        config = {"meta": {"stage": "wsl"}}
        issues = validate_config(config)
        assert any("tools" in i and "[ERROR]" in i for i in issues)

    def test_tool_missing_required_field(self):
        config = {
            "meta": {"stage": "wsl"},
            "tools": {
                "bad-tool": {
                    "category": "core",
                    # missing: type, path, entry_point
                }
            },
        }
        issues = validate_config(config)
        error_texts = " ".join(issues)
        assert "[ERROR]" in error_texts
        assert "path" in error_texts or "entry_point" in error_texts

    def test_nonexistent_path_returns_warning(self):
        config = {
            "meta": {"stage": "wsl"},
            "tools": {
                "ghost-tool": {
                    "category": "core",
                    "type": "python-cli",
                    "path": "/nonexistent/path/that/does/not/exist",
                    "entry_point": "ghost",
                }
            },
        }
        issues = validate_config(config)
        warnings = [i for i in issues if i.startswith("[WARNING]")]
        assert warnings, "Expected at least one warning for non-existent path"
        assert "ghost-tool" in warnings[0]

    def test_empty_config_returns_errors(self):
        issues = validate_config({})
        assert len(issues) >= 2  # meta and tools both missing

    def test_tools_not_dict_returns_error(self):
        config = {"meta": {}, "tools": "not-a-dict"}
        issues = validate_config(config)
        assert any("[ERROR]" in i for i in issues)


# ─────────────────────────────────────────────────────────────────────────────
# current_platform
# ─────────────────────────────────────────────────────────────────────────────

class TestCurrentPlatform:
    VALID_PLATFORMS = {"macos", "wsl", "windows", "linux"}

    def test_returns_valid_string(self):
        result = current_platform()
        assert result in self.VALID_PLATFORMS

    def test_returns_string(self):
        assert isinstance(current_platform(), str)


# ─────────────────────────────────────────────────────────────────────────────
# detect_project_mode
# ─────────────────────────────────────────────────────────────────────────────

class TestDetectProjectMode:
    def test_home_path_is_native(self):
        result = detect_project_mode(str(Path.home() / "projects" / "myapp"))
        assert result["hook_mode"] == "native"

    def test_mnt_path_is_native_with_warning(self):
        result = detect_project_mode("/mnt/d/repos/client")
        assert result["hook_mode"] == "native"
        assert result["warnings"], "Expected a warning for /mnt/ path"

    def test_windows_drive_path_is_wsl_bridge(self):
        result = detect_project_mode("D:\\repos\\client")
        assert result["hook_mode"] == "wsl-bridge"

    def test_windows_drive_path_forward_slash(self):
        result = detect_project_mode("C:/repos/myapp")
        assert result["hook_mode"] == "wsl-bridge"

    def test_home_prefix_path_is_native(self):
        result = detect_project_mode("/home/user/projects")
        assert result["hook_mode"] == "native"

    def test_returns_dict_with_required_keys(self):
        result = detect_project_mode("/tmp/some-project")
        assert "hook_mode" in result
        assert "warnings" in result
        assert isinstance(result["warnings"], list)


# ─────────────────────────────────────────────────────────────────────────────
# list_tools
# ─────────────────────────────────────────────────────────────────────────────

class TestListTools:
    def test_returns_all_tools(self):
        tools = list_tools(MINIMAL_CONFIG)
        names = [t["name"] for t in tools]
        assert "jira-tools" in names
        assert "s3-tools" in names

    def test_includes_name_key(self):
        tools = list_tools(MINIMAL_CONFIG)
        for tool in tools:
            assert "name" in tool

    def test_filter_by_core(self):
        tools = list_tools(MINIMAL_CONFIG, category="core")
        assert all(t["category"] == "core" for t in tools)
        names = [t["name"] for t in tools]
        assert "jira-tools" in names
        assert "s3-tools" not in names

    def test_filter_by_optional(self):
        tools = list_tools(MINIMAL_CONFIG, category="optional")
        assert all(t["category"] == "optional" for t in tools)
        names = [t["name"] for t in tools]
        assert "s3-tools" in names
        assert "jira-tools" not in names

    def test_empty_tools(self):
        config = {"meta": {}, "tools": {}}
        assert list_tools(config) == []

    def test_no_tools_key(self):
        config = {"meta": {}}
        assert list_tools(config) == []

    def test_category_filter_no_match(self):
        tools = list_tools(MINIMAL_CONFIG, category="optional")
        # jira-tools is core, so should not appear
        names = [t["name"] for t in tools]
        assert "jira-tools" not in names


# ─────────────────────────────────────────────────────────────────────────────
# list_projects
# ─────────────────────────────────────────────────────────────────────────────

class TestListProjects:
    def test_returns_projects(self):
        projects = list_projects(MINIMAL_CONFIG)
        assert len(projects) == 1
        assert projects[0]["name"] == "sandbox"

    def test_includes_name_key(self):
        projects = list_projects(MINIMAL_CONFIG)
        for p in projects:
            assert "name" in p

    def test_preserves_project_fields(self):
        projects = list_projects(MINIMAL_CONFIG)
        sandbox = next(p for p in projects if p["name"] == "sandbox")
        assert sandbox["path"] == "/tmp/sandbox"
        assert "jira-tools" in sandbox["tools"]

    def test_empty_projects(self):
        config = {"meta": {}, "tools": {}, "projects": {}}
        assert list_projects(config) == []

    def test_no_projects_key(self):
        config = {"meta": {}, "tools": {}}
        assert list_projects(config) == []

    def test_multiple_projects(self):
        config = {
            "meta": {},
            "tools": {},
            "projects": {
                "alpha": {"path": "/tmp/alpha", "tools": []},
                "beta": {"path": "/tmp/beta", "tools": []},
            },
        }
        projects = list_projects(config)
        names = [p["name"] for p in projects]
        assert "alpha" in names
        assert "beta" in names


# ─────────────────────────────────────────────────────────────────────────────
# CLI tests (using click.testing.CliRunner)
# ─────────────────────────────────────────────────────────────────────────────

class TestCLI:
    def test_platform_command(self):
        runner = CliRunner()
        result = runner.invoke(cli, ["platform"])
        assert result.exit_code == 0
        assert result.output.strip() in {"macos", "wsl", "windows", "linux"}

    def test_tools_command(self, tmp_path):
        p = _write_yaml(tmp_path, MINIMAL_CONFIG)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "tools"])
        assert result.exit_code == 0
        import json as _json
        tools = _json.loads(result.output)
        assert isinstance(tools, list)
        names = [t["name"] for t in tools]
        assert "jira-tools" in names

    def test_tools_command_with_category(self, tmp_path):
        p = _write_yaml(tmp_path, MINIMAL_CONFIG)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "tools", "--category", "core"])
        assert result.exit_code == 0
        import json as _json
        tools = _json.loads(result.output)
        assert all(t["category"] == "core" for t in tools)

    def test_projects_command(self, tmp_path):
        p = _write_yaml(tmp_path, MINIMAL_CONFIG)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "projects"])
        assert result.exit_code == 0
        import json as _json
        projects = _json.loads(result.output)
        assert isinstance(projects, list)
        assert projects[0]["name"] == "sandbox"

    def test_validate_command_valid(self, tmp_path):
        # Create the tool paths so no path warnings
        for tool_name in MINIMAL_CONFIG["tools"]:
            Path(f"/tmp/{tool_name}").mkdir(exist_ok=True)
        p = _write_yaml(tmp_path, MINIMAL_CONFIG)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "validate"])
        assert result.exit_code == 0
        assert "valid" in result.output.lower() or not result.output.startswith("[ERROR]")

    def test_validate_command_with_missing_field(self, tmp_path):
        bad_config = {
            "meta": {"stage": "wsl"},
            "tools": {
                "broken": {"category": "core"}  # missing path, type, entry_point
            },
        }
        p = _write_yaml(tmp_path, bad_config)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(p), "validate"])
        assert result.exit_code == 0  # validate prints, doesn't exit non-zero
        assert "[ERROR]" in result.output

    def test_validate_missing_config_file(self, tmp_path):
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(tmp_path / "nope.yaml"), "validate"])
        assert result.exit_code != 0
