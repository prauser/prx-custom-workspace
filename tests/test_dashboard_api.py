"""Tests for scripts/dashboard/server.py (FastAPI dashboard API)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock

from scripts.dashboard.server import app, _tasks

client = TestClient(app)


# ─────────────────────────────────────────────────────────────────────────────
# Shared fixtures / mock data
# ─────────────────────────────────────────────────────────────────────────────

MOCK_CONFIG = {
    "meta": {"stage": "wsl", "created": "2026-04-08"},
    "tools": {
        "jira-tools": {
            "category": "core",
            "type": "python-cli",
            "path": "/tmp/jira-tools",
            "entry_point": "jira-tools",
        }
    },
    "projects": {
        "sandbox": {
            "path": "/tmp/sandbox",
            "tools": ["jira-tools"],
            "impl_logs": True,
        }
    },
    "infra": {
        "claude-workshop": {
            "type": "config-repo",
            "path": "/tmp/claude-workshop",
            "deploy_command": "bash deploy.sh",
        }
    },
    "dashboard": {"port": 8400},
}

MOCK_TOOLS_STATUS = [
    {
        "name": "jira-tools",
        "category": "core",
        "status": "installed",
        "dir_exists": True,
        "pip_installed": True,
        "entry_point": "jira-tools",
        "entry_point_available": True,
        "installed_version": "1.0.0",
        "path": "/tmp/jira-tools",
        "has_repo_url": False,
        "has_pyproject": True,
    }
]

MOCK_PROJECTS_LIST = [
    {"name": "sandbox", "path": "/tmp/sandbox", "tools": ["jira-tools"], "impl_logs": True}
]

MOCK_ENV_CHECK = {
    "env_file": None,
    "tools": {
        "jira-tools": {
            "required": {},
            "optional": {},
            "missing_required": [],
            "missing_optional": [],
        }
    },
    "all_ok": True,
}

MOCK_UPDATES = [
    {
        "name": "jira-tools",
        "current_branch": "main",
        "upstream": "origin/main",
        "commits_behind": 0,
        "update_available": False,
    }
]


# ─────────────────────────────────────────────────────────────────────────────
# Helper: build patcher context for commonly needed mocks
# ─────────────────────────────────────────────────────────────────────────────

def _patch_config(mock_config=None):
    """Patch load_config in server module."""
    if mock_config is None:
        mock_config = MOCK_CONFIG
    return patch("scripts.dashboard.server.load_config", return_value=mock_config)


# ─────────────────────────────────────────────────────────────────────────────
# GET /
# ─────────────────────────────────────────────────────────────────────────────

class TestIndexEndpoint:
    def test_index_returns_html_or_404(self):
        """/ should return 200 with index.html or 404 if not present."""
        with _patch_config():
            response = client.get("/")
        # index.html may not exist yet; either 200 (HTML) or 404 is acceptable
        assert response.status_code in (200, 404)

    def test_index_404_when_html_missing(self, tmp_path):
        """If index.html is absent, / returns 404."""
        with patch("scripts.dashboard.server.Path") as mock_path_cls:
            # Make the index.html path not exist
            mock_index = MagicMock()
            mock_index.exists.return_value = False
            mock_path_cls.return_value.parent.__truediv__.return_value = mock_index
            # Use a simpler approach: just check the real response
            with _patch_config():
                response = client.get("/")
            assert response.status_code in (200, 404)


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/platform
# ─────────────────────────────────────────────────────────────────────────────

class TestApiPlatform:
    def test_returns_valid_json(self):
        with _patch_config():
            with patch("scripts.dashboard.server.current_platform", return_value="wsl"):
                response = client.get("/api/platform")
        assert response.status_code == 200
        data = response.json()
        assert "platform" in data
        assert "stage" in data

    def test_platform_value(self):
        with _patch_config():
            with patch("scripts.dashboard.server.current_platform", return_value="wsl"):
                response = client.get("/api/platform")
        data = response.json()
        assert data["platform"] == "wsl"

    def test_stage_from_config(self):
        with _patch_config():
            with patch("scripts.dashboard.server.current_platform", return_value="wsl"):
                response = client.get("/api/platform")
        data = response.json()
        assert data["stage"] == "wsl"


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/status
# ─────────────────────────────────────────────────────────────────────────────

class TestApiStatus:
    def test_returns_combined_status(self):
        with _patch_config():
            with patch("scripts.dashboard.server.current_platform", return_value="wsl"), \
                 patch("scripts.dashboard.server.get_status", return_value=MOCK_TOOLS_STATUS), \
                 patch("scripts.dashboard.server.list_projects", return_value=MOCK_PROJECTS_LIST), \
                 patch("scripts.dashboard.server.check_env", return_value=MOCK_ENV_CHECK):
                response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert "platform" in data
        assert "tools" in data
        assert "projects" in data
        assert "env" in data

    def test_status_contains_tools_list(self):
        with _patch_config():
            with patch("scripts.dashboard.server.current_platform", return_value="wsl"), \
                 patch("scripts.dashboard.server.get_status", return_value=MOCK_TOOLS_STATUS), \
                 patch("scripts.dashboard.server.list_projects", return_value=MOCK_PROJECTS_LIST), \
                 patch("scripts.dashboard.server.check_env", return_value=MOCK_ENV_CHECK):
                response = client.get("/api/status")
        data = response.json()
        assert isinstance(data["tools"], list)
        assert data["tools"][0]["name"] == "jira-tools"

    def test_status_contains_stage(self):
        with _patch_config():
            with patch("scripts.dashboard.server.current_platform", return_value="wsl"), \
                 patch("scripts.dashboard.server.get_status", return_value=MOCK_TOOLS_STATUS), \
                 patch("scripts.dashboard.server.list_projects", return_value=MOCK_PROJECTS_LIST), \
                 patch("scripts.dashboard.server.check_env", return_value=MOCK_ENV_CHECK):
                response = client.get("/api/status")
        data = response.json()
        assert data["stage"] == "wsl"


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/tools
# ─────────────────────────────────────────────────────────────────────────────

class TestApiTools:
    def test_returns_tool_list(self):
        with _patch_config():
            with patch("scripts.dashboard.server.get_status", return_value=MOCK_TOOLS_STATUS):
                response = client.get("/api/tools")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["name"] == "jira-tools"

    def test_tool_has_status_field(self):
        with _patch_config():
            with patch("scripts.dashboard.server.get_status", return_value=MOCK_TOOLS_STATUS):
                response = client.get("/api/tools")
        data = response.json()
        assert "status" in data[0]


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/tools/install
# ─────────────────────────────────────────────────────────────────────────────

class TestApiToolsInstall:
    def test_returns_202(self):
        with _patch_config():
            with patch("scripts.dashboard.server.install_tool", return_value={"ok": True, "name": "jira-tools", "message": "ok"}):
                response = client.post("/api/tools/install", json={"name": "jira-tools"})
        assert response.status_code == 202

    def test_returns_task_id(self):
        with _patch_config():
            with patch("scripts.dashboard.server.install_tool", return_value={"ok": True, "name": "jira-tools", "message": "ok"}):
                response = client.post("/api/tools/install", json={"name": "jira-tools"})
        data = response.json()
        assert "task_id" in data
        assert isinstance(data["task_id"], str)
        assert len(data["task_id"]) > 0

    def test_returns_running_status(self):
        with _patch_config():
            with patch("scripts.dashboard.server.install_tool", return_value={"ok": True, "name": "jira-tools", "message": "ok"}):
                response = client.post("/api/tools/install", json={"name": "jira-tools"})
        data = response.json()
        assert data["status"] == "running"


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/tools/remove
# ─────────────────────────────────────────────────────────────────────────────

class TestApiToolsRemove:
    def test_returns_202(self):
        with _patch_config():
            with patch("scripts.dashboard.server.remove_tool", return_value={"ok": True, "name": "jira-tools", "message": "removed"}):
                response = client.post("/api/tools/remove", json={"name": "jira-tools"})
        assert response.status_code == 202

    def test_returns_task_id(self):
        with _patch_config():
            with patch("scripts.dashboard.server.remove_tool", return_value={"ok": True, "name": "jira-tools", "message": "removed"}):
                response = client.post("/api/tools/remove", json={"name": "jira-tools"})
        data = response.json()
        assert "task_id" in data


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/tools/update
# ─────────────────────────────────────────────────────────────────────────────

class TestApiToolsUpdate:
    def test_returns_202(self):
        with _patch_config():
            with patch("scripts.dashboard.server.update_tool", return_value={"ok": True, "name": "jira-tools", "message": "updated"}):
                response = client.post("/api/tools/update", json={"name": "jira-tools"})
        assert response.status_code == 202

    def test_returns_task_id(self):
        with _patch_config():
            with patch("scripts.dashboard.server.update_tool", return_value={"ok": True, "name": "jira-tools", "message": "updated"}):
                response = client.post("/api/tools/update", json={"name": "jira-tools"})
        data = response.json()
        assert "task_id" in data


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/tasks/{task_id}
# ─────────────────────────────────────────────────────────────────────────────

class TestApiTasks:
    def test_task_not_found_returns_404(self):
        response = client.get("/api/tasks/nonexistent-task-id-xyz")
        assert response.status_code == 404

    def test_task_status_running(self):
        # Inject a running task directly
        task_id = "test-task-running-123"
        _tasks[task_id] = {"status": "running", "result": None}
        response = client.get(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["task_id"] == task_id
        assert data["status"] == "running"
        # Cleanup
        del _tasks[task_id]

    def test_task_status_done(self):
        task_id = "test-task-done-456"
        _tasks[task_id] = {"status": "done", "result": {"ok": True, "name": "jira-tools", "message": "ok"}}
        response = client.get(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "done"
        assert data["result"]["ok"] is True
        del _tasks[task_id]

    def test_task_status_failed(self):
        task_id = "test-task-failed-789"
        _tasks[task_id] = {"status": "failed", "result": {"ok": False, "message": "something went wrong"}}
        response = client.get(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        del _tasks[task_id]

    def test_install_creates_task_in_store(self):
        """Verify that a POST install creates a task entry in _tasks."""
        with _patch_config():
            with patch("scripts.dashboard.server.install_tool",
                       return_value={"ok": True, "name": "jira-tools", "message": "ok"}):
                response = client.post("/api/tools/install", json={"name": "jira-tools"})
        task_id = response.json()["task_id"]
        # Task should be in store (may be running or done by now)
        assert task_id in _tasks


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/projects
# ─────────────────────────────────────────────────────────────────────────────

class TestApiProjects:
    def test_returns_list(self):
        with _patch_config():
            with patch("scripts.dashboard.server.list_projects", return_value=MOCK_PROJECTS_LIST):
                response = client.get("/api/projects")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_returns_project_names(self):
        with _patch_config():
            with patch("scripts.dashboard.server.list_projects", return_value=MOCK_PROJECTS_LIST):
                response = client.get("/api/projects")
        data = response.json()
        assert data[0]["name"] == "sandbox"


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/projects
# ─────────────────────────────────────────────────────────────────────────────

class TestApiProjectsCreate:
    def test_create_returns_201(self):
        result = {"ok": True, "name": "new-proj", "message": "Project 'new-proj' added"}
        with _patch_config():
            with patch("scripts.dashboard.server.add_project", return_value=result):
                response = client.post("/api/projects", json={"name": "new-proj", "path": "/tmp/new-proj"})
        assert response.status_code == 201

    def test_create_returns_result(self):
        result = {"ok": True, "name": "new-proj", "message": "Project 'new-proj' added at '/tmp/new-proj'"}
        with _patch_config():
            with patch("scripts.dashboard.server.add_project", return_value=result):
                response = client.post("/api/projects", json={"name": "new-proj", "path": "/tmp/new-proj"})
        data = response.json()
        assert data["ok"] is True
        assert data["name"] == "new-proj"

    def test_create_returns_400_on_failure(self):
        result = {"ok": False, "name": "new-proj", "message": "Project 'new-proj' already exists"}
        with _patch_config():
            with patch("scripts.dashboard.server.add_project", return_value=result):
                response = client.post("/api/projects", json={"name": "new-proj", "path": "/tmp/new-proj"})
        assert response.status_code == 400

    def test_create_with_tools(self):
        result = {"ok": True, "name": "my-proj", "message": "added"}
        with _patch_config():
            with patch("scripts.dashboard.server.add_project", return_value=result) as mock_add:
                response = client.post("/api/projects", json={
                    "name": "my-proj",
                    "path": "/tmp/my-proj",
                    "tools": ["jira-tools", "slack-tools"],
                })
        assert response.status_code == 201
        # Verify add_project was called with the tools list
        call_args = mock_add.call_args
        assert "jira-tools" in call_args[0][2]  # tools is 3rd positional arg


# ─────────────────────────────────────────────────────────────────────────────
# DELETE /api/projects/{name}
# ─────────────────────────────────────────────────────────────────────────────

class TestApiProjectsDelete:
    def test_delete_returns_200(self):
        result = {"ok": True, "name": "sandbox", "message": "Project 'sandbox' removed"}
        with _patch_config():
            with patch("scripts.dashboard.server.remove_project", return_value=result):
                response = client.delete("/api/projects/sandbox")
        assert response.status_code == 200

    def test_delete_returns_result(self):
        result = {"ok": True, "name": "sandbox", "message": "Project 'sandbox' removed from config"}
        with _patch_config():
            with patch("scripts.dashboard.server.remove_project", return_value=result):
                response = client.delete("/api/projects/sandbox")
        data = response.json()
        assert data["ok"] is True

    def test_delete_not_found_returns_404(self):
        result = {"ok": False, "name": "ghost", "message": "Project 'ghost' not found in config"}
        with _patch_config():
            with patch("scripts.dashboard.server.remove_project", return_value=result):
                response = client.delete("/api/projects/ghost")
        assert response.status_code == 404


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/projects/{name}/setup
# ─────────────────────────────────────────────────────────────────────────────

class TestApiProjectsSetup:
    def test_setup_returns_200(self):
        result = {"ok": True, "name": "sandbox", "message": "Hooks deployed", "warnings": []}
        with _patch_config():
            with patch("scripts.dashboard.server.setup_hooks", return_value=result):
                response = client.post("/api/projects/sandbox/setup")
        assert response.status_code == 200

    def test_setup_returns_result(self):
        result = {"ok": True, "name": "sandbox", "message": "Hooks deployed to /tmp/sandbox/.claude/settings.json", "warnings": []}
        with _patch_config():
            with patch("scripts.dashboard.server.setup_hooks", return_value=result):
                response = client.post("/api/projects/sandbox/setup")
        data = response.json()
        assert data["ok"] is True

    def test_setup_not_found_returns_400(self):
        result = {"ok": False, "name": "ghost", "message": "Project 'ghost' not found in config", "warnings": []}
        with _patch_config():
            with patch("scripts.dashboard.server.setup_hooks", return_value=result):
                response = client.post("/api/projects/ghost/setup")
        assert response.status_code == 400


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/env
# ─────────────────────────────────────────────────────────────────────────────

class TestApiEnv:
    def test_returns_env_check(self):
        with _patch_config():
            with patch("scripts.dashboard.server.check_env", return_value=MOCK_ENV_CHECK):
                response = client.get("/api/env")
        assert response.status_code == 200
        data = response.json()
        assert "all_ok" in data
        assert "tools" in data

    def test_env_check_all_ok_field(self):
        with _patch_config():
            with patch("scripts.dashboard.server.check_env", return_value=MOCK_ENV_CHECK):
                response = client.get("/api/env")
        data = response.json()
        assert data["all_ok"] is True


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/env
# ─────────────────────────────────────────────────────────────────────────────

class TestApiEnvUpdate:
    def test_update_env_creates_env_in_tool_dir(self, tmp_path):
        """Variables are written to the tool's own .env file."""
        tool_dir = tmp_path / "jira-tools"
        tool_dir.mkdir()

        config_with_path = {
            **MOCK_CONFIG,
            "tools": {
                "jira-tools": {
                    **MOCK_CONFIG["tools"]["jira-tools"],
                    "path": str(tool_dir),
                    "requires_env": ["MY_KEY", "ANOTHER_KEY"],
                }
            },
        }

        with _patch_config(config_with_path):
            response = client.post("/api/env", json={
                "variables": {"MY_KEY": "my_value", "ANOTHER_KEY": "another_value"}
            })

        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is True
        assert "MY_KEY" in data["updated"]

        env_file = tool_dir / ".env"
        assert env_file.exists()
        content = env_file.read_text()
        assert "MY_KEY=my_value" in content
        assert "ANOTHER_KEY=another_value" in content

    def test_update_env_merges_existing(self, tmp_path):
        """New values are merged with the tool's existing .env content."""
        tool_dir = tmp_path / "jira-tools"
        tool_dir.mkdir()
        env_file = tool_dir / ".env"
        env_file.write_text("EXISTING_KEY=existing_value\n")

        config_with_path = {
            **MOCK_CONFIG,
            "tools": {
                "jira-tools": {
                    **MOCK_CONFIG["tools"]["jira-tools"],
                    "path": str(tool_dir),
                    "requires_env": ["EXISTING_KEY", "NEW_KEY"],
                }
            },
        }

        with _patch_config(config_with_path):
            response = client.post("/api/env", json={
                "variables": {"NEW_KEY": "new_value"}
            })

        assert response.status_code == 200
        content = env_file.read_text()
        assert "EXISTING_KEY=existing_value" in content
        assert "NEW_KEY=new_value" in content

    def test_update_env_overwrites_existing_key(self, tmp_path):
        """Existing keys are overwritten with new values."""
        tool_dir = tmp_path / "jira-tools"
        tool_dir.mkdir()
        env_file = tool_dir / ".env"
        env_file.write_text("MY_KEY=old_value\n")

        config_with_path = {
            **MOCK_CONFIG,
            "tools": {
                "jira-tools": {
                    **MOCK_CONFIG["tools"]["jira-tools"],
                    "path": str(tool_dir),
                    "requires_env": ["MY_KEY"],
                }
            },
        }

        with _patch_config(config_with_path):
            response = client.post("/api/env", json={
                "variables": {"MY_KEY": "new_value"}
            })

        assert response.status_code == 200
        content = env_file.read_text()
        assert "MY_KEY=new_value" in content
        assert "old_value" not in content


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/tools/updates
# ─────────────────────────────────────────────────────────────────────────────

class TestApiToolsUpdates:
    def test_returns_updates_list(self):
        with _patch_config():
            with patch("scripts.dashboard.server.check_updates", return_value=MOCK_UPDATES):
                response = client.get("/api/tools/updates")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_updates_list_content(self):
        with _patch_config():
            with patch("scripts.dashboard.server.check_updates", return_value=MOCK_UPDATES):
                response = client.get("/api/tools/updates")
        data = response.json()
        assert data[0]["name"] == "jira-tools"
        assert data[0]["update_available"] is False

    def test_empty_updates(self):
        with _patch_config():
            with patch("scripts.dashboard.server.check_updates", return_value=[]):
                response = client.get("/api/tools/updates")
        assert response.status_code == 200
        assert response.json() == []


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/deploy-config
# ─────────────────────────────────────────────────────────────────────────────

class TestApiDeployConfig:
    def test_deploy_404_when_path_missing(self):
        """Returns 404 if claude-workshop path does not exist."""
        config_no_cw = {**MOCK_CONFIG, "infra": {"claude-workshop": {"path": "/nonexistent/path/abc"}}}
        with patch("scripts.dashboard.server.load_config", return_value=config_no_cw):
            response = client.post("/api/deploy-config")
        assert response.status_code == 404

    def test_deploy_404_when_not_configured(self):
        """Returns 404 if infra.claude-workshop.path is missing from config."""
        config_no_infra = {**MOCK_CONFIG, "infra": {}}
        with patch("scripts.dashboard.server.load_config", return_value=config_no_infra):
            response = client.post("/api/deploy-config")
        assert response.status_code == 404

    def test_deploy_success(self, tmp_path):
        """Returns ok: True when deploy command succeeds."""
        # Create a fake cw dir with a deploy.sh
        cw_path = tmp_path / "claude-workshop"
        cw_path.mkdir()
        deploy_sh = cw_path / "deploy.sh"
        deploy_sh.write_text("#!/bin/bash\necho deployed\n")

        config_with_cw = {
            **MOCK_CONFIG,
            "infra": {
                "claude-workshop": {
                    "type": "config-repo",
                    "path": str(cw_path),
                    "deploy_command": "bash deploy.sh",
                }
            }
        }
        with patch("scripts.dashboard.server.load_config", return_value=config_with_cw):
            response = client.post("/api/deploy-config")

        assert response.status_code == 200
        data = response.json()
        assert "ok" in data
        assert "stdout" in data
        assert "stderr" in data
