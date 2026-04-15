"""
server.py — FastAPI dashboard server for ovdr-workplace.

Exposes all script functions as REST API endpoints.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from scripts.workspace_config import (
    load_config,
    save_config,
    validate_config,
    current_platform,
    list_tools,
    list_projects,
    _DEFAULT_CONFIG_PATH,
)
from scripts.install_tools import get_status, install_tool, remove_tool, update_tool, install_all, check_updates
from scripts.check_env import check_env, find_env_file, load_dotenv_file
from scripts.setup_project import add_project, remove_project, setup_hooks

# ─────────────────────────────────────────────────────────────────────────────
# App setup
# ─────────────────────────────────────────────────────────────────────────────

app = FastAPI(title="OVDR Workplace Dashboard", version="0.1.0")

# In-memory task store
_tasks: dict[str, dict] = {}


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _config() -> dict:
    """Load and return the current workspace config."""
    return load_config()


def _run_bg(task_id: str, fn, *args, **kwargs) -> None:
    """Execute fn in background, storing result in _tasks."""
    try:
        result = fn(*args, **kwargs)
        _tasks[task_id] = {"status": "done", "result": result}
    except Exception as e:
        _tasks[task_id] = {"status": "failed", "result": {"ok": False, "message": str(e)}}


# ─────────────────────────────────────────────────────────────────────────────
# Pydantic models
# ─────────────────────────────────────────────────────────────────────────────

class ToolAction(BaseModel):
    name: str


class ProjectCreate(BaseModel):
    name: str
    path: str
    tools: list[str] = []


class EnvUpdate(BaseModel):
    variables: dict[str, str]


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/")
async def index():
    """Serve the dashboard HTML frontend."""
    html_path = Path(__file__).parent / "index.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(html_path)


@app.get("/api/status")
async def api_status():
    """Return combined status: tools, projects, env check, platform."""
    config = _config()
    return {
        "platform": current_platform(),
        "stage": config.get("meta", {}).get("stage"),
        "tools": get_status(config),
        "projects": list_projects(config),
        "env": check_env(config),
    }


@app.get("/api/tools")
async def api_tools():
    """Return tool list with status."""
    config = _config()
    return get_status(config)


@app.post("/api/tools/install", status_code=202)
async def api_tools_install(body: ToolAction, background_tasks: BackgroundTasks):
    """Start background install of a tool, returns task_id."""
    task_id = str(uuid.uuid4())
    _tasks[task_id] = {"status": "running", "result": None}
    background_tasks.add_task(_run_bg, task_id, install_tool, body.name, _config())
    return {"task_id": task_id, "status": "running"}


@app.post("/api/tools/remove", status_code=202)
async def api_tools_remove(body: ToolAction, background_tasks: BackgroundTasks):
    """Start background removal of a tool, returns task_id."""
    task_id = str(uuid.uuid4())
    _tasks[task_id] = {"status": "running", "result": None}
    background_tasks.add_task(_run_bg, task_id, remove_tool, body.name, _config())
    return {"task_id": task_id, "status": "running"}


@app.post("/api/tools/update", status_code=202)
async def api_tools_update(body: ToolAction, background_tasks: BackgroundTasks):
    """Start background update of a tool, returns task_id."""
    task_id = str(uuid.uuid4())
    _tasks[task_id] = {"status": "running", "result": None}
    background_tasks.add_task(_run_bg, task_id, update_tool, body.name, _config())
    return {"task_id": task_id, "status": "running"}


@app.get("/api/tools/updates")
async def api_tools_updates():
    """Check for available updates across all tools."""
    config = _config()
    return check_updates(config)


@app.get("/api/tasks/{task_id}")
async def api_task_status(task_id: str):
    """Return status of a background task by task_id."""
    if task_id not in _tasks:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    return {"task_id": task_id, **_tasks[task_id]}


@app.get("/api/projects")
async def api_projects():
    """Return list of registered projects."""
    config = _config()
    return list_projects(config)


@app.post("/api/projects", status_code=201)
async def api_projects_create(body: ProjectCreate):
    """Register a new project in workspace.yaml."""
    config = _config()
    result = add_project(body.name, body.path, body.tools, config, _DEFAULT_CONFIG_PATH)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@app.delete("/api/projects/{name}")
async def api_projects_delete(name: str):
    """Remove a project from workspace.yaml."""
    config = _config()
    result = remove_project(name, config, _DEFAULT_CONFIG_PATH)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("message"))
    return result


@app.post("/api/projects/{name}/setup")
async def api_projects_setup(name: str):
    """Deploy hooks (.claude/settings.json) for a project."""
    config = _config()
    result = setup_hooks(name, config)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@app.get("/api/env")
async def api_env():
    """Return environment variable check results with env_guide metadata."""
    config = _config()
    result = check_env(config)

    # Enrich with env_guide and placeholder hints from workspace.yaml
    tools_config = config.get("tools") or {}
    for tool_name, tool_env in result.get("tools", {}).items():
        tc = tools_config.get(tool_name, {})
        tool_env["env_guide"] = tc.get("env_guide", "")
        tool_env["entry_point"] = tc.get("entry_point", tool_name)

    return result


@app.post("/api/env")
async def api_update_env(body: EnvUpdate):
    """Distribute env variables to each tool's own .env file."""
    config = _config()
    tools_config = config.get("tools") or {}

    # Build a map: var_name -> tool_name -> tool_path
    var_to_tool: dict[str, str] = {}
    for tool_name, tool_data in tools_config.items():
        if not isinstance(tool_data, dict):
            continue
        for var in (tool_data.get("requires_env") or []) + (tool_data.get("optional_env") or []):
            var_to_tool[var] = tool_data.get("path", "")

    # Group incoming variables by tool path
    by_path: dict[str, dict[str, str]] = {}
    for key, value in body.variables.items():
        tool_path = var_to_tool.get(key, "")
        if not tool_path:
            continue
        by_path.setdefault(tool_path, {})[key] = value

    # Write to each tool's .env
    updated_files: list[str] = []
    for tool_path, new_vars in by_path.items():
        env_path = Path(tool_path) / ".env"

        # Read existing
        existing: dict[str, str] = {}
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, _, v = stripped.partition("=")
                k = k.strip()
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                    v = v[1:-1]
                if k:
                    existing[k] = v

        # Merge
        existing.update(new_vars)

        # Write
        lines = [f"{k}={v}" for k, v in existing.items()]
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        updated_files.append(str(env_path))

    return {"ok": True, "updated": list(body.variables.keys()), "env_files": updated_files}


@app.post("/api/deploy-config")
async def api_deploy_config():
    """Run claude-workshop deploy.sh if configured and path exists."""
    config = _config()
    cw = config.get("infra", {}).get("claude-workshop", {})
    cw_path = cw.get("path")
    deploy_cmd = cw.get("deploy_command", "bash deploy.sh")

    if not cw_path or not Path(cw_path).exists():
        raise HTTPException(status_code=404, detail="claude-workshop not found")

    import subprocess
    result = subprocess.run(
        deploy_cmd.split(),
        cwd=cw_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {
        "ok": result.returncode == 0,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


@app.get("/api/platform")
async def api_platform():
    """Return current platform info."""
    config = _config()
    return {
        "platform": current_platform(),
        "stage": config.get("meta", {}).get("stage"),
    }
