"""
setup_project.py — Project registration + Claude Code hooks deployment.

Adds/removes projects from workspace.yaml and generates .claude/settings.json
with hook commands for each registered project.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import click

# Allow running as `python3 scripts/setup_project.py` from project root
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.workspace_config import (
    load_config,
    save_config,
    detect_project_mode,
    list_projects,
    current_platform,
    _DEFAULT_CONFIG_PATH,
)

# ─────────────────────────────────────────────────────────────────────────────
# Workspace path (used to build absolute hook command paths)
# ─────────────────────────────────────────────────────────────────────────────

_WORKSPACE_PATH = Path(__file__).resolve().parent.parent
_HOOKS_DIR = _WORKSPACE_PATH / "scripts" / "hooks"

# Hook scripts to include in settings.json
_HOOK_SCRIPTS = {
    "PreToolUse": [
        {
            "matcher": "Agent",
            "script": "log-agent-usage.sh",
        },
    ],
    "PostToolUse": [
        {
            "matcher": "Write|Edit",
            "script": "log-file-change.sh",
        },
    ],
}

# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────


def add_project(
    name: str,
    path: str,
    tools: list[str],
    config: dict,
    config_path=None,
) -> dict:
    """Add a project to workspace.yaml.

    Args:
        name: Project identifier.
        path: Absolute or home-relative path to the project.
        tools: List of tool names the project uses.
        config: Loaded workspace config dict (mutated in place).
        config_path: Path to workspace.yaml to save. Defaults to _DEFAULT_CONFIG_PATH.

    Returns:
        {"ok": bool, "name": str, "message": str}
    """
    if config_path is None:
        config_path = _DEFAULT_CONFIG_PATH

    # Ensure projects key exists
    if "projects" not in config or config["projects"] is None:
        config["projects"] = {}

    projects = config["projects"]

    if name in projects:
        return {
            "ok": False,
            "name": name,
            "message": f"Project '{name}' already exists in config",
        }

    projects[name] = {
        "path": path,
        "tools": tools,
        "impl_logs": True,
    }

    save_config(config_path, config)

    return {
        "ok": True,
        "name": name,
        "message": f"Project '{name}' added at '{path}'",
    }


def remove_project(
    name: str,
    config: dict,
    config_path=None,
) -> dict:
    """Remove a project from workspace.yaml.

    Does NOT delete .claude/settings.json from the project directory.

    Args:
        name: Project identifier.
        config: Loaded workspace config dict (mutated in place).
        config_path: Path to workspace.yaml to save. Defaults to _DEFAULT_CONFIG_PATH.

    Returns:
        {"ok": bool, "name": str, "message": str}
    """
    if config_path is None:
        config_path = _DEFAULT_CONFIG_PATH

    projects = config.get("projects") or {}

    if name not in projects:
        return {
            "ok": False,
            "name": name,
            "message": f"Project '{name}' not found in config",
        }

    del projects[name]
    config["projects"] = projects

    save_config(config_path, config)

    return {
        "ok": True,
        "name": name,
        "message": f"Project '{name}' removed from config",
    }


def generate_settings_json(project: dict, config: dict) -> dict:
    """Build the .claude/settings.json structure with hook commands and MCP server.

    Args:
        project: Project dict (must have "path" key).
        config: Loaded workspace config dict.

    Returns:
        Settings dict suitable for .claude/settings.json.
    """
    project_path = project.get("path", "")
    mode_info = detect_project_mode(project_path)
    hook_mode = mode_info.get("hook_mode", "native")

    def _cmd(script_name: str) -> str:
        script_path = str(_HOOKS_DIR / script_name)
        if hook_mode == "wsl-bridge":
            return f"wsl bash {script_path}"
        return f"bash {script_path}"

    hooks: dict = {}
    for event, entries in _HOOK_SCRIPTS.items():
        hooks[event] = [
            {
                "matcher": entry["matcher"],
                "hooks": [
                    {"type": "command", "command": _cmd(entry["script"])}
                ],
            }
            for entry in entries
        ]

    # MCP server for workspace tool discovery
    mcp_server_path = str(_WORKSPACE_PATH / "scripts" / "mcp_server.py")
    if hook_mode == "wsl-bridge":
        mcp_command = "wsl"
        mcp_args = ["python3", mcp_server_path]
    else:
        mcp_command = "python3"
        mcp_args = [mcp_server_path]

    return {
        "hooks": hooks,
        "mcpServers": {
            "ovdr-workspace": {
                "command": mcp_command,
                "args": mcp_args,
            },
        },
    }


def setup_hooks(name: str, config: dict) -> dict:
    """Generate .claude/settings.json in the project directory.

    Args:
        name: Project identifier (must exist in config["projects"]).
        config: Loaded workspace config dict.

    Returns:
        {"ok": bool, "name": str, "message": str, "warnings": list[str]}
    """
    projects = config.get("projects") or {}
    if name not in projects:
        return {
            "ok": False,
            "name": name,
            "message": f"Project '{name}' not found in config",
            "warnings": [],
        }

    project = {"name": name, **projects[name]}
    project_path = project.get("path", "")

    # Expand home directory
    expanded_path = str(Path(project_path).expanduser())

    mode_info = detect_project_mode(project_path)
    warnings = mode_info.get("warnings", [])

    settings = generate_settings_json(project, config)

    # Create .claude/ directory in project path
    claude_dir = Path(expanded_path) / ".claude"
    try:
        claude_dir.mkdir(parents=True, exist_ok=True)
        settings_file = claude_dir / "settings.json"
        settings_file.write_text(
            json.dumps(settings, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        return {
            "ok": False,
            "name": name,
            "message": f"Failed to write settings.json: {exc}",
            "warnings": warnings,
        }

    return {
        "ok": True,
        "name": name,
        "message": f"Hooks deployed to '{claude_dir / 'settings.json'}'",
        "warnings": warnings,
    }


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────


@click.group()
@click.option(
    "--config",
    "config_path",
    default=None,
    help="Path to workspace.yaml (default: project root)",
)
@click.pass_context
def cli(ctx: click.Context, config_path: Optional[str]) -> None:
    """ovdr-workplace project registration + hooks CLI."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path


@cli.command("add")
@click.argument("name")
@click.argument("path")
@click.option(
    "--tools",
    default="",
    help="Comma-separated tool names (e.g. jira-tools,slack-tools)",
)
@click.pass_context
def cmd_add(ctx: click.Context, name: str, path: str, tools: str) -> None:
    """Register a project by NAME at PATH."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    tool_list = [t.strip() for t in tools.split(",") if t.strip()] if tools else []
    result = add_project(name, path, tool_list, config, config_path)
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["ok"]:
        sys.exit(1)


@cli.command("remove")
@click.argument("name")
@click.pass_context
def cmd_remove(ctx: click.Context, name: str) -> None:
    """Unregister a project by NAME from workspace.yaml."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    result = remove_project(name, config, config_path)
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["ok"]:
        sys.exit(1)


@cli.command("setup")
@click.argument("name")
@click.pass_context
def cmd_setup(ctx: click.Context, name: str) -> None:
    """Deploy hook scripts (.claude/settings.json) for project NAME."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    result = setup_hooks(name, config)
    for w in result.get("warnings", []):
        click.echo(f"[WARNING] {w}", err=True)
    click.echo(json.dumps(
        {k: v for k, v in result.items() if k != "warnings"},
        ensure_ascii=False,
        indent=2,
    ))
    if not result["ok"]:
        sys.exit(1)


@cli.command("list")
@click.pass_context
def cmd_list(ctx: click.Context) -> None:
    """List all registered projects as JSON."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    projects = list_projects(config)
    click.echo(json.dumps(projects, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli()
