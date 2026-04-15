"""Tests for scripts/install_tools.py"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch, call

import pytest
import yaml
from click.testing import CliRunner

# Add project root to path so we can import scripts package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.install_tools import (
    _detect_current_branch,
    _detect_upstream,
    _get_tool_config,
    _has_pyproject,
    _parse_pip_show,
    _pip_cmd,
    _run,
    check_updates,
    cli,
    get_status,
    install_all,
    install_tool,
    remove_tool,
    update_tool,
)
import scripts.install_tools as install_tools_module


# ─────────────────────────────────────────────────────────────────────────────
# Helpers / Fixtures
# ─────────────────────────────────────────────────────────────────────────────

def _make_completed(returncode=0, stdout="", stderr=""):
    """Create a mock CompletedProcess."""
    result = MagicMock(spec=subprocess.CompletedProcess)
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


def _write_yaml(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "workspace.yaml"
    p.write_text(yaml.dump(data, allow_unicode=True, default_flow_style=False))
    return p


def _make_tool_dir(tmp_path: Path, tool_name: str, with_pyproject: bool = True) -> Path:
    """Create a tool directory, optionally with pyproject.toml."""
    d = tmp_path / tool_name
    d.mkdir(parents=True, exist_ok=True)
    if with_pyproject:
        (d / "pyproject.toml").write_text("[project]\nname = 'test'\nversion = '0.1.0'\n")
    return d


MINIMAL_CONFIG = {
    "meta": {"stage": "wsl", "created": "2026-04-08"},
    "tools": {
        "jira-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/jira-tools",
            "repo": "https://github.com/prauser/jira-tools.git",
            "entry_point": "jira-tools",
            "post_install_test": "jira-tools --help",
        },
        "slack-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/slack-tools",
            "entry_point": "slack-tools",
        },
        "s3-tools": {
            "category": "optional",
            "type": "python-cli",
            "path": "/tmp/s3-tools",
            "entry_point": "s3",
        },
    },
}


@pytest.fixture(autouse=True)
def reset_pip_cmd_cache():
    """Reset the _pip_cmd cache between tests."""
    original = install_tools_module._pip_cmd_cache
    install_tools_module._pip_cmd_cache = None
    yield
    install_tools_module._pip_cmd_cache = original


# ─────────────────────────────────────────────────────────────────────────────
# _pip_cmd
# ─────────────────────────────────────────────────────────────────────────────

class TestPipCmd:
    def test_returns_uv_pip_when_uv_available(self):
        with patch("shutil.which", return_value="/usr/bin/uv"):
            result = _pip_cmd()
        assert result == ["uv", "pip"]

    def test_returns_pip_when_uv_not_available(self):
        with patch("shutil.which", return_value=None):
            result = _pip_cmd()
        assert result == ["pip"]

    def test_caches_result(self):
        with patch("shutil.which", return_value="/usr/bin/uv") as mock_which:
            _pip_cmd()
            _pip_cmd()
        # which should have been called only once (cache hit on second call)
        assert mock_which.call_count == 1


# ─────────────────────────────────────────────────────────────────────────────
# _run
# ─────────────────────────────────────────────────────────────────────────────

class TestRun:
    def test_calls_subprocess_run_with_correct_args(self):
        mock_result = _make_completed(returncode=0, stdout="hello")
        with patch("subprocess.run", return_value=mock_result) as mock_run:
            result = _run(["echo", "hello"], cwd="/tmp", timeout=60)
        mock_run.assert_called_once_with(
            ["echo", "hello"],
            cwd="/tmp",
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0

    def test_does_not_raise_on_nonzero_exit(self):
        mock_result = _make_completed(returncode=1, stderr="error")
        with patch("subprocess.run", return_value=mock_result):
            result = _run(["false"])
        assert result.returncode == 1

    def test_timeout_returns_synthetic_result(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["sleep", "999"], timeout=300)):
            result = _run(["sleep", "999"], timeout=300)
        assert result.returncode == -1
        assert "timed out" in result.stderr
        assert "300s" in result.stderr


# ─────────────────────────────────────────────────────────────────────────────
# _parse_pip_show
# ─────────────────────────────────────────────────────────────────────────────

class TestParsePipShow:
    def test_parses_version(self):
        output = "Name: jira-tools\nVersion: 1.2.3\nSummary: A tool\n"
        parsed = _parse_pip_show(output)
        assert parsed["Version"] == "1.2.3"
        assert parsed["Name"] == "jira-tools"

    def test_handles_empty_output(self):
        assert _parse_pip_show("") == {}

    def test_ignores_lines_without_colon_space(self):
        output = "Name: mytool\nsome line without colon\nVersion: 0.1\n"
        parsed = _parse_pip_show(output)
        assert "Name" in parsed
        assert "Version" in parsed
        assert "some line without colon" not in parsed

    def test_parses_multiword_value(self):
        output = "Home-page: https://example.com/tool\n"
        parsed = _parse_pip_show(output)
        assert parsed["Home-page"] == "https://example.com/tool"


# ─────────────────────────────────────────────────────────────────────────────
# _get_tool_config
# ─────────────────────────────────────────────────────────────────────────────

class TestGetToolConfig:
    def test_returns_tool_dict_with_name(self):
        tool = _get_tool_config("jira-tools", MINIMAL_CONFIG)
        assert tool is not None
        assert tool["name"] == "jira-tools"
        assert tool["category"] == "core"

    def test_returns_none_for_unknown_tool(self):
        tool = _get_tool_config("nonexistent-tool", MINIMAL_CONFIG)
        assert tool is None

    def test_returns_none_for_empty_config(self):
        tool = _get_tool_config("jira-tools", {"tools": {}})
        assert tool is None


# ─────────────────────────────────────────────────────────────────────────────
# _has_pyproject
# ─────────────────────────────────────────────────────────────────────────────

class TestHasPyproject:
    def test_returns_true_when_file_exists(self, tmp_path):
        d = _make_tool_dir(tmp_path, "mytool", with_pyproject=True)
        assert _has_pyproject(str(d)) is True

    def test_returns_false_when_file_missing(self, tmp_path):
        d = _make_tool_dir(tmp_path, "mytool", with_pyproject=False)
        assert _has_pyproject(str(d)) is False

    def test_returns_false_for_nonexistent_dir(self, tmp_path):
        assert _has_pyproject(str(tmp_path / "nonexistent")) is False


# ─────────────────────────────────────────────────────────────────────────────
# get_status
# ─────────────────────────────────────────────────────────────────────────────

class TestGetStatus:
    def _make_config(self, tmp_path: Path, tools_extra: dict | None = None) -> dict:
        """Build a config with paths under tmp_path."""
        tools = {
            "jira-tools": {
                "category": "core",
                "type": "python-cli",
                "path": str(tmp_path / "jira-tools"),
                "repo": "https://github.com/prauser/jira-tools.git",
                "entry_point": "jira-tools",
            },
        }
        if tools_extra:
            tools.update(tools_extra)
        return {"meta": {}, "tools": tools}

    def test_installed_tool_shows_installed_status(self, tmp_path):
        d = _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tmp_path)

        pip_show_output = "Name: jira-tools\nVersion: 1.0.0\n"

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=0, stdout=pip_show_output)
            return _make_completed(returncode=1)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value="/usr/bin/jira-tools"):
            statuses = get_status(config)

        jira = next(s for s in statuses if s["name"] == "jira-tools")
        assert jira["status"] == "installed"
        assert jira["pip_installed"] is True
        assert jira["entry_point_available"] is True
        assert jira["installed_version"] == "1.0.0"
        assert jira["dir_exists"] is True
        assert jira["has_pyproject"] is True
        assert jira["has_repo_url"] is True

    def test_pip_installed_but_no_entrypoint(self, tmp_path):
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tmp_path)

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=0, stdout="Name: jira-tools\nVersion: 1.0.0\n")
            return _make_completed(returncode=1)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            statuses = get_status(config)

        jira = next(s for s in statuses if s["name"] == "jira-tools")
        assert jira["status"] == "installed-no-entrypoint"

    def test_dir_exists_not_installed(self, tmp_path):
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tmp_path)

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=1, stderr="not found")

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            statuses = get_status(config)

        jira = next(s for s in statuses if s["name"] == "jira-tools")
        assert jira["status"] == "dir-exists"
        assert jira["pip_installed"] is False
        assert jira["dir_exists"] is True

    def test_not_installed_no_dir_with_repo(self, tmp_path):
        """Dir doesn't exist, has repo URL → not-installed (can be cloned)."""
        config = self._make_config(tmp_path)  # path doesn't exist in tmp_path

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=1)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            statuses = get_status(config)

        jira = next(s for s in statuses if s["name"] == "jira-tools")
        assert jira["status"] == "not-installed"
        assert jira["dir_exists"] is False
        assert jira["has_repo_url"] is True

    def test_not_installable_no_dir_no_repo(self, tmp_path):
        """Dir doesn't exist and no repo URL → not-installable."""
        config = {
            "meta": {},
            "tools": {
                "s3-tools": {
                    "category": "optional",
                    "type": "python-cli",
                    "path": str(tmp_path / "s3-tools"),  # doesn't exist
                    "entry_point": "s3",
                    # no repo
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=1)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            statuses = get_status(config)

        s3 = next(s for s in statuses if s["name"] == "s3-tools")
        assert s3["status"] == "not-installable"

    def test_returns_all_required_fields(self, tmp_path):
        config = self._make_config(tmp_path)

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=1)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            statuses = get_status(config)

        required_fields = {
            "name", "category", "status", "dir_exists", "pip_installed",
            "entry_point", "entry_point_available", "installed_version",
            "path", "has_repo_url", "has_pyproject",
        }
        for s in statuses:
            assert required_fields.issubset(s.keys()), f"Missing fields in {s}"


# ─────────────────────────────────────────────────────────────────────────────
# install_tool
# ─────────────────────────────────────────────────────────────────────────────

class TestInstallTool:
    def test_happy_path_clone_and_install(self, tmp_path):
        """Dir doesn't exist, has repo URL → clone + install."""
        tool_path = str(tmp_path / "jira-tools")
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "repo": "https://github.com/prauser/jira-tools.git",
                    "entry_point": "jira-tools",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)  # not installed
            if "clone" in cmd:
                # Simulate clone creating the directory with pyproject.toml
                Path(tool_path).mkdir(parents=True, exist_ok=True)
                (Path(tool_path) / "pyproject.toml").write_text("[project]\n")
                return _make_completed(returncode=0)
            if "install" in cmd:
                return _make_completed(returncode=0)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value="/usr/bin/jira-tools"):
            result = install_tool("jira-tools", config)

        assert result["ok"] is True
        assert result["name"] == "jira-tools"
        assert "Successfully installed" in result["message"]

    def test_already_installed_returns_ok(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "jira-tools",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=0, stdout="Name: jira-tools\nVersion: 1.0.0\n")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = install_tool("jira-tools", config)

        assert result["ok"] is True
        assert "Already installed" in result["message"]

    def test_tool_not_in_config_returns_error(self):
        result = install_tool("nonexistent-tool", MINIMAL_CONFIG)
        assert result["ok"] is False
        assert "not found" in result["message"]

    def test_no_dir_no_repo_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "s3-tools")
        config = {
            "meta": {},
            "tools": {
                "s3-tools": {
                    "category": "optional",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "s3",
                    # no repo
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = install_tool("s3-tools", config)

        assert result["ok"] is False
        assert "no repo URL" in result["message"] or "Directory does not exist" in result["message"]

    def test_no_pyproject_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "mytool")
        _make_tool_dir(tmp_path, "mytool", with_pyproject=False)
        config = {
            "meta": {},
            "tools": {
                "mytool": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "mytool",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = install_tool("mytool", config)

        assert result["ok"] is False
        assert "pyproject.toml" in result["message"]

    def test_clone_failure_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "repo": "https://github.com/prauser/jira-tools.git",
                    "entry_point": "jira-tools",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            if "clone" in cmd:
                return _make_completed(returncode=128, stderr="fatal: repository not found")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = install_tool("jira-tools", config)

        assert result["ok"] is False
        assert "git clone failed" in result["message"]

    def test_pip_install_failure_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "jira-tools",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            if "install" in cmd:
                return _make_completed(returncode=1, stderr="pip error")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = install_tool("jira-tools", config)

        assert result["ok"] is False
        assert "pip install failed" in result["message"]

    def test_missing_entry_point_warns(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "jira-tools",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            if "install" in cmd:
                return _make_completed(returncode=0)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            result = install_tool("jira-tools", config)

        assert result["ok"] is True
        assert "warnings" in result["message"]
        assert "Entry point" in result["message"]

    def test_post_install_test_failure_warns(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "jira-tools",
                    "post_install_test": "jira-tools --help",
                }
            },
        }

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            if "install" in cmd:
                return _make_completed(returncode=0)
            if cmd == ["jira-tools", "--help"]:
                return _make_completed(returncode=1, stderr="command not found")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value="/usr/bin/jira-tools"):
            result = install_tool("jira-tools", config)

        assert result["ok"] is True
        assert "warnings" in result["message"]
        assert "post_install_test" in result["message"]

    def test_install_with_existing_dir(self, tmp_path):
        """Dir already exists with pyproject.toml, not installed → install directly."""
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "entry_point": "jira-tools",
                }
            },
        }

        calls = []

        def mock_run(cmd, cwd=None, timeout=300):
            calls.append(cmd)
            if "show" in cmd:
                return _make_completed(returncode=1)
            if "install" in cmd:
                return _make_completed(returncode=0)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value="/usr/bin/jira-tools"):
            result = install_tool("jira-tools", config)

        assert result["ok"] is True
        # Should NOT have called git clone
        assert not any("clone" in c for c in calls)


# ─────────────────────────────────────────────────────────────────────────────
# remove_tool
# ─────────────────────────────────────────────────────────────────────────────

class TestRemoveTool:
    def test_successful_removal_with_pip(self, tmp_path):
        install_tools_module._pip_cmd_cache = ["pip"]

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run) as mock_r:
            result = remove_tool("jira-tools", MINIMAL_CONFIG)

        assert result["ok"] is True
        assert "Successfully removed" in result["message"]
        # pip uninstall should include -y
        args_used = mock_r.call_args[0][0]
        assert "-y" in args_used

    def test_successful_removal_with_uv(self, tmp_path):
        install_tools_module._pip_cmd_cache = ["uv", "pip"]

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run) as mock_r:
            result = remove_tool("jira-tools", MINIMAL_CONFIG)

        assert result["ok"] is True
        # uv pip uninstall should NOT include -y
        args_used = mock_r.call_args[0][0]
        assert "-y" not in args_used

    def test_tool_not_found_returns_error(self):
        result = remove_tool("nonexistent-tool", MINIMAL_CONFIG)
        assert result["ok"] is False
        assert "not found" in result["message"]

    def test_pip_uninstall_failure_returns_error(self):
        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=0, stdout="Name: jira-tools\nVersion: 1.0.0\n")
            return _make_completed(returncode=1, stderr="uninstall error")

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = remove_tool("jira-tools", MINIMAL_CONFIG)

        assert result["ok"] is False
        assert "pip uninstall failed" in result["message"]

    def test_remove_tool_not_installed_returns_ok(self):
        """remove_tool is idempotent: if the tool is not pip-installed, returns ok=True."""
        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1, stderr="WARNING: Package(s) not found: jira-tools")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = remove_tool("jira-tools", MINIMAL_CONFIG)

        assert result["ok"] is True
        assert "not installed" in result["message"] or "nothing to remove" in result["message"]


# ─────────────────────────────────────────────────────────────────────────────
# update_tool
# ─────────────────────────────────────────────────────────────────────────────

class TestUpdateTool:
    def _make_config(self, tool_path: str) -> dict:
        return {
            "meta": {},
            "tools": {
                "jira-tools": {
                    "category": "core",
                    "type": "python-cli",
                    "path": tool_path,
                    "repo": "https://github.com/prauser/jira-tools.git",
                    "entry_point": "jira-tools",
                }
            },
        }

    def test_happy_path(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tool_path)

        def mock_run(cmd, cwd=None, timeout=300):
            if "remote" in cmd and "-v" in cmd:
                return _make_completed(returncode=0, stdout="origin\thttps://github.com/prauser/jira-tools.git (fetch)\n")
            if "status" in cmd:
                return _make_completed(returncode=0, stdout="")  # clean
            if "pull" in cmd:
                return _make_completed(returncode=0, stdout="Already up to date.")
            if "install" in cmd:
                return _make_completed(returncode=0)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = update_tool("jira-tools", config)

        assert result["ok"] is True
        assert "Successfully updated" in result["message"]

    def test_no_dir_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")  # doesn't exist
        config = self._make_config(tool_path)

        result = update_tool("jira-tools", config)
        assert result["ok"] is False
        assert "does not exist" in result["message"]

    def test_no_remote_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tool_path)

        def mock_run(cmd, cwd=None, timeout=300):
            if "remote" in cmd:
                return _make_completed(returncode=0, stdout="")  # no remote output
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = update_tool("jira-tools", config)

        assert result["ok"] is False
        assert "No git remote" in result["message"]

    def test_dirty_tree_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tool_path)

        def mock_run(cmd, cwd=None, timeout=300):
            if "remote" in cmd and "-v" in cmd:
                return _make_completed(returncode=0, stdout="origin\thttps://github.com/prauser/jira-tools.git (fetch)\n")
            if "status" in cmd:
                return _make_completed(returncode=0, stdout=" M somefile.py\n")  # dirty
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = update_tool("jira-tools", config)

        assert result["ok"] is False
        assert "Uncommitted changes" in result["message"]

    def test_git_pull_failure_returns_error(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        config = self._make_config(tool_path)

        def mock_run(cmd, cwd=None, timeout=300):
            if "remote" in cmd and "-v" in cmd:
                return _make_completed(returncode=0, stdout="origin\thttps://github.com/prauser/jira-tools.git (fetch)\n")
            if "status" in cmd:
                return _make_completed(returncode=0, stdout="")
            if "pull" in cmd:
                return _make_completed(returncode=1, stderr="network error")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = update_tool("jira-tools", config)

        assert result["ok"] is False
        assert "git pull failed" in result["message"]

    def test_tool_not_in_config_returns_error(self):
        result = update_tool("nonexistent-tool", MINIMAL_CONFIG)
        assert result["ok"] is False
        assert "not found" in result["message"]

    def test_update_without_pyproject_skips_pip_install(self, tmp_path):
        """Dir exists, has remote, clean, pulls OK, but no pyproject.toml → skip pip install."""
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=False)
        config = self._make_config(tool_path)

        calls = []

        def mock_run(cmd, cwd=None, timeout=300):
            calls.append(cmd)
            if "remote" in cmd and "-v" in cmd:
                return _make_completed(returncode=0, stdout="origin\thttps://github.com/prauser/jira-tools.git (fetch)\n")
            if "status" in cmd:
                return _make_completed(returncode=0, stdout="")
            if "pull" in cmd:
                return _make_completed(returncode=0)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            result = update_tool("jira-tools", config)

        assert result["ok"] is True
        # Should not have called pip install
        assert not any("install" in c for c in calls)


# ─────────────────────────────────────────────────────────────────────────────
# install_all
# ─────────────────────────────────────────────────────────────────────────────

class TestInstallAll:
    def test_core_only_installs_core_tools(self, tmp_path):
        """install_all with include_optional=False only processes core tools."""
        installed_names = []

        def mock_install_tool(name, config):
            installed_names.append(name)
            return {"ok": True, "name": name, "message": f"Installed {name}"}

        with patch("scripts.install_tools.install_tool", side_effect=mock_install_tool):
            results = install_all(MINIMAL_CONFIG, include_optional=False)

        # Only core tools: jira-tools, slack-tools (not s3-tools which is optional)
        assert "jira-tools" in installed_names
        assert "slack-tools" in installed_names
        assert "s3-tools" not in installed_names

    def test_include_optional_installs_all_tools(self, tmp_path):
        installed_names = []

        def mock_install_tool(name, config):
            installed_names.append(name)
            return {"ok": True, "name": name, "message": f"Installed {name}"}

        with patch("scripts.install_tools.install_tool", side_effect=mock_install_tool):
            results = install_all(MINIMAL_CONFIG, include_optional=True)

        assert "jira-tools" in installed_names
        assert "slack-tools" in installed_names
        assert "s3-tools" in installed_names

    def test_continues_on_individual_failure(self, tmp_path):
        """Failures in one tool don't stop the rest."""
        def mock_install_tool(name, config):
            if name == "jira-tools":
                return {"ok": False, "name": name, "message": "Clone failed"}
            return {"ok": True, "name": name, "message": f"Installed {name}"}

        with patch("scripts.install_tools.install_tool", side_effect=mock_install_tool):
            results = install_all(MINIMAL_CONFIG, include_optional=False)

        # Both were attempted
        names_in_results = [r["name"] for r in results]
        assert "jira-tools" in names_in_results
        assert "slack-tools" in names_in_results
        # jira-tools failed but slack-tools succeeded
        jira_result = next(r for r in results if r["name"] == "jira-tools")
        slack_result = next(r for r in results if r["name"] == "slack-tools")
        assert jira_result["ok"] is False
        assert slack_result["ok"] is True

    def test_returns_list_of_dicts(self):
        def mock_install_tool(name, config):
            return {"ok": True, "name": name, "message": "ok"}

        with patch("scripts.install_tools.install_tool", side_effect=mock_install_tool):
            results = install_all(MINIMAL_CONFIG, include_optional=False)

        assert isinstance(results, list)
        for r in results:
            assert isinstance(r, dict)
            assert "ok" in r
            assert "name" in r


# ─────────────────────────────────────────────────────────────────────────────
# check_updates
# ─────────────────────────────────────────────────────────────────────────────

class TestCheckUpdates:
    def _make_config(self, tools: dict) -> dict:
        return {"meta": {}, "tools": tools}

    def test_updates_available(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools")
        config = self._make_config({
            "jira-tools": {
                "category": "core",
                "type": "python-cli",
                "path": tool_path,
                "repo": "https://github.com/prauser/jira-tools.git",
                "entry_point": "jira-tools",
            }
        })

        def mock_run(cmd, cwd=None, timeout=300):
            if "rev-parse" in cmd and "--git-dir" in cmd:
                return _make_completed(returncode=0, stdout=".git")
            if "rev-parse" in cmd and "@{upstream}" in " ".join(cmd):
                return _make_completed(returncode=0, stdout="origin/main")
            if "remote" in cmd and "--abbrev-ref" not in cmd:
                return _make_completed(returncode=0, stdout="origin\n")
            if "fetch" in cmd:
                return _make_completed(returncode=0)
            if "rev-list" in cmd:
                return _make_completed(returncode=0, stdout="3")
            if "rev-parse" in cmd and "--abbrev-ref" in cmd:
                return _make_completed(returncode=0, stdout="main")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            results = check_updates(config)

        assert len(results) == 1
        r = results[0]
        assert r["name"] == "jira-tools"
        assert r["commits_behind"] == 3
        assert r["update_available"] is True

    def test_no_dir_skipped(self, tmp_path):
        tool_path = str(tmp_path / "agentlens")  # doesn't exist
        config = self._make_config({
            "agentlens": {
                "category": "core",
                "type": "python-lib",
                "path": tool_path,
                "repo": "https://github.com/prauser/agentlens.git",
                "entry_point": "alens",
            }
        })

        with patch("scripts.install_tools._run") as mock_run:
            results = check_updates(config)

        assert results == []
        mock_run.assert_not_called()

    def test_not_a_git_repo_skipped(self, tmp_path):
        tool_path = str(tmp_path / "slack-tools")
        _make_tool_dir(tmp_path, "slack-tools")
        config = self._make_config({
            "slack-tools": {
                "category": "core",
                "type": "python-cli",
                "path": tool_path,
                "entry_point": "slack-tools",
            }
        })

        def mock_run(cmd, cwd=None, timeout=300):
            if "rev-parse" in cmd and "--git-dir" in cmd:
                return _make_completed(returncode=128, stderr="not a git repository")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            results = check_updates(config)

        assert results == []

    def test_no_upstream_skipped(self, tmp_path):
        tool_path = str(tmp_path / "slack-tools")
        _make_tool_dir(tmp_path, "slack-tools")
        config = self._make_config({
            "slack-tools": {
                "category": "core",
                "type": "python-cli",
                "path": tool_path,
                "entry_point": "slack-tools",
            }
        })

        def mock_run(cmd, cwd=None, timeout=300):
            if "rev-parse" in cmd and "--git-dir" in cmd:
                return _make_completed(returncode=0, stdout=".git")
            if "@{upstream}" in " ".join(cmd):
                return _make_completed(returncode=128, stderr="no upstream")
            if "remote" in cmd and "--abbrev-ref" not in cmd:
                return _make_completed(returncode=0, stdout="")  # no remotes
            if "rev-parse" in cmd and "--abbrev-ref" in cmd:
                return _make_completed(returncode=0, stdout="main")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            results = check_updates(config)

        assert results == []

    def test_up_to_date(self, tmp_path):
        tool_path = str(tmp_path / "jira-tools")
        _make_tool_dir(tmp_path, "jira-tools")
        config = self._make_config({
            "jira-tools": {
                "category": "core",
                "type": "python-cli",
                "path": tool_path,
                "repo": "https://github.com/prauser/jira-tools.git",
                "entry_point": "jira-tools",
            }
        })

        def mock_run(cmd, cwd=None, timeout=300):
            if "rev-parse" in cmd and "--git-dir" in cmd:
                return _make_completed(returncode=0, stdout=".git")
            if "@{upstream}" in " ".join(cmd):
                return _make_completed(returncode=0, stdout="origin/main")
            if "fetch" in cmd:
                return _make_completed(returncode=0)
            if "rev-list" in cmd:
                return _make_completed(returncode=0, stdout="0")
            if "rev-parse" in cmd and "--abbrev-ref" in cmd:
                return _make_completed(returncode=0, stdout="main")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            results = check_updates(config)

        assert len(results) == 1
        assert results[0]["commits_behind"] == 0
        assert results[0]["update_available"] is False


# ─────────────────────────────────────────────────────────────────────────────
# CLI tests
# ─────────────────────────────────────────────────────────────────────────────

class TestCLI:
    def _make_config_file(self, tmp_path: Path) -> Path:
        tools = {
            "jira-tools": {
                "category": "core",
                "type": "python-cli",
                "path": str(tmp_path / "jira-tools"),
                "repo": "https://github.com/prauser/jira-tools.git",
                "entry_point": "jira-tools",
            },
            "s3-tools": {
                "category": "optional",
                "type": "python-cli",
                "path": str(tmp_path / "s3-tools"),
                "entry_point": "s3",
            },
        }
        data = {"meta": {"stage": "wsl"}, "tools": tools}
        return _write_yaml(tmp_path, data)

    def test_status_command_returns_json(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=1)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value=None):
            result = runner.invoke(cli, ["--config", str(cfg), "status"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)
        names = [d["name"] for d in data]
        assert "jira-tools" in names

    def test_install_by_name(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        _make_tool_dir(tmp_path, "jira-tools", with_pyproject=True)
        runner = CliRunner()

        def mock_run(cmd, cwd=None, timeout=300):
            if "show" in cmd:
                return _make_completed(returncode=1)
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run), \
             patch("shutil.which", return_value="/usr/bin/jira-tools"):
            result = runner.invoke(cli, ["--config", str(cfg), "install", "jira-tools"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["name"] == "jira-tools"

    def test_install_all_flag(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        mock_results = [{"ok": True, "name": "jira-tools", "message": "ok"}]
        with patch("scripts.install_tools.install_all", return_value=mock_results):
            result = runner.invoke(cli, ["--config", str(cfg), "install", "--all"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)

    def test_install_core_flag(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        mock_results = [{"ok": True, "name": "jira-tools", "message": "ok"}]
        with patch("scripts.install_tools.install_all", return_value=mock_results) as mock_ia:
            result = runner.invoke(cli, ["--config", str(cfg), "install", "--core"])

        assert result.exit_code == 0
        # Verify it was called with include_optional=False
        mock_ia.assert_called_once()
        _, kwargs = mock_ia.call_args
        assert kwargs.get("include_optional") is False or mock_ia.call_args[0][1] is False

    def test_install_no_args_returns_error(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(cfg), "install"])
        assert result.exit_code != 0

    def test_remove_command(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        mock_result = {"ok": True, "name": "jira-tools", "message": "Successfully removed: jira-tools"}
        with patch("scripts.install_tools.remove_tool", return_value=mock_result):
            result = runner.invoke(cli, ["--config", str(cfg), "remove", "jira-tools"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_update_by_name(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        mock_result = {"ok": True, "name": "jira-tools", "message": "Successfully updated: jira-tools"}
        with patch("scripts.install_tools.update_tool", return_value=mock_result):
            result = runner.invoke(cli, ["--config", str(cfg), "update", "jira-tools"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_update_all_flag(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        mock_result = {"ok": True, "name": "jira-tools", "message": "ok"}
        with patch("scripts.install_tools.update_tool", return_value=mock_result):
            result = runner.invoke(cli, ["--config", str(cfg), "update", "--all"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)

    def test_update_no_args_returns_error(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(cfg), "update"])
        assert result.exit_code != 0

    def test_check_updates_command(self, tmp_path):
        cfg = self._make_config_file(tmp_path)
        runner = CliRunner()

        mock_results = [
            {"name": "jira-tools", "current_branch": "main", "upstream": "origin/main",
             "commits_behind": 2, "update_available": True}
        ]
        with patch("scripts.install_tools.check_updates", return_value=mock_results):
            result = runner.invoke(cli, ["--config", str(cfg), "check-updates"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)
        assert data[0]["commits_behind"] == 2

    def test_missing_config_file_exits_nonzero(self, tmp_path):
        runner = CliRunner()
        result = runner.invoke(cli, ["--config", str(tmp_path / "nope.yaml"), "status"])
        assert result.exit_code != 0


# ─────────────────────────────────────────────────────────────────────────────
# _detect_current_branch / _detect_upstream
# ─────────────────────────────────────────────────────────────────────────────

class TestDetectHelpers:
    def test_detect_current_branch_success(self, tmp_path):
        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=0, stdout="main\n")

        with patch("scripts.install_tools._run", side_effect=mock_run):
            branch = _detect_current_branch(str(tmp_path))

        assert branch == "main"

    def test_detect_current_branch_failure_returns_none(self, tmp_path):
        def mock_run(cmd, cwd=None, timeout=300):
            return _make_completed(returncode=128, stderr="not a git repo")

        with patch("scripts.install_tools._run", side_effect=mock_run):
            branch = _detect_current_branch(str(tmp_path))

        assert branch is None

    def test_detect_upstream_via_at_upstream(self, tmp_path):
        def mock_run(cmd, cwd=None, timeout=300):
            if "@{upstream}" in " ".join(cmd):
                return _make_completed(returncode=0, stdout="origin/main\n")
            return _make_completed(returncode=0, stdout="main\n")

        with patch("scripts.install_tools._run", side_effect=mock_run):
            upstream = _detect_upstream(str(tmp_path))

        assert upstream == "origin/main"

    def test_detect_upstream_fallback_to_origin(self, tmp_path):
        def mock_run(cmd, cwd=None, timeout=300):
            if "@{upstream}" in " ".join(cmd):
                return _make_completed(returncode=128, stderr="no upstream")
            if "remote" in cmd and "--abbrev-ref" not in cmd:
                return _make_completed(returncode=0, stdout="origin\n")
            if "--abbrev-ref" in cmd:
                return _make_completed(returncode=0, stdout="master\n")
            return _make_completed(returncode=0, stdout="master\n")

        with patch("scripts.install_tools._run", side_effect=mock_run):
            upstream = _detect_upstream(str(tmp_path))

        assert upstream == "origin/master"

    def test_detect_upstream_no_remote_returns_none(self, tmp_path):
        def mock_run(cmd, cwd=None, timeout=300):
            if "@{upstream}" in " ".join(cmd):
                return _make_completed(returncode=128, stderr="no upstream")
            if "remote" in cmd and "--abbrev-ref" not in cmd:
                return _make_completed(returncode=0, stdout="")  # no remotes
            if "--abbrev-ref" in cmd:
                return _make_completed(returncode=0, stdout="main\n")
            return _make_completed(returncode=0)

        with patch("scripts.install_tools._run", side_effect=mock_run):
            upstream = _detect_upstream(str(tmp_path))

        assert upstream is None
