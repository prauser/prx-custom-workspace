"""
workspace_config.py — YAML 로드, 저장, 검증, 플랫폼 감지

Core config module for ovdr-workplace. All other scripts depend on this.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
from pathlib import Path
from typing import Optional

import click
import yaml

# ─────────────────────────────────────────────────────────────────────────────
# Default path
# ─────────────────────────────────────────────────────────────────────────────

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "workspace.yaml"


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _expand_value(value: str) -> str:
    """Expand ~ and ${ENV_VAR} in a string value."""
    # Expand ~ only for path-like strings
    if isinstance(value, str) and (value.startswith("~/") or value.startswith("~\\")):
        value = str(Path(value).expanduser())
    # Substitute ${ENV_VAR} with environment variable (leave as-is if not set)
    if isinstance(value, str):
        value = re.sub(
            r"\$\{([^}]+)\}",
            lambda m: os.environ.get(m.group(1), m.group(0)),
            value,
        )
    return value


def _expand_all(obj):
    """Recursively expand ~ and ${ENV} in all string values of a dict/list."""
    if isinstance(obj, dict):
        return {k: _expand_all(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_expand_all(item) for item in obj]
    elif isinstance(obj, str):
        return _expand_value(obj)
    return obj


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def load_config(path=None) -> dict:
    """Load workspace YAML, expand ~ and substitute ${ENV_VAR}.

    Args:
        path: Path to workspace.yaml. Defaults to project root workspace.yaml.

    Returns:
        Parsed and expanded config dict.
    """
    if path is None:
        path = _DEFAULT_CONFIG_PATH
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if raw is None:
        return {}
    return _expand_all(raw)


def save_config(path, config: dict) -> None:
    """Save config dict to YAML file.

    Args:
        path: Destination file path.
        config: Config dict to serialise.
    """
    config_path = Path(path)
    with config_path.open("w", encoding="utf-8") as fh:
        yaml.dump(
            config,
            fh,
            allow_unicode=True,
            default_flow_style=False,
            sort_keys=False,
        )


def validate_config(config: dict) -> list[str]:
    """Validate config structure and paths.

    Returns:
        List of warning/error strings. Empty list means valid.
        Prefix '[ERROR]' for required-field violations, '[WARNING]' for
        non-fatal issues such as missing paths on disk.
    """
    issues: list[str] = []

    # Required top-level keys
    for key in ("meta", "tools"):
        if key not in config:
            issues.append(f"[ERROR] Missing required top-level key: '{key}'")

    tools = config.get("tools")
    if not isinstance(tools, dict):
        if "tools" in config:
            issues.append("[ERROR] 'tools' must be a mapping")
        return issues

    required_tool_fields = ("category", "type", "path", "entry_point")
    for tool_name, tool_data in tools.items():
        if not isinstance(tool_data, dict):
            issues.append(f"[ERROR] Tool '{tool_name}': definition must be a mapping")
            continue
        for field in required_tool_fields:
            if field not in tool_data:
                issues.append(
                    f"[ERROR] Tool '{tool_name}': missing required field '{field}'"
                )
        # Path existence check (warning only)
        tool_path = tool_data.get("path")
        if tool_path and not Path(tool_path).exists():
            issues.append(
                f"[WARNING] Tool '{tool_name}': path does not exist: {tool_path}"
            )

    return issues


def current_platform() -> str:
    """Detect the current execution platform.

    Returns:
        One of: 'macos', 'wsl', 'windows', 'linux'
    """
    system = platform.system()

    if system == "Darwin":
        return "macos"

    if system == "Windows":
        return "windows"

    # Linux — check for WSL
    proc_version = Path("/proc/version")
    if proc_version.exists():
        try:
            content = proc_version.read_text(encoding="utf-8", errors="ignore")
            if re.search(r"microsoft|WSL", content, re.IGNORECASE):
                return "wsl"
        except OSError:
            pass

    return "linux"


def detect_project_mode(path: str) -> dict:
    """Analyse a project path and determine the appropriate hook mode.

    Args:
        path: Absolute or home-relative path to the project.

    Returns:
        Dict with keys:
            hook_mode  — 'native' or 'wsl-bridge'
            warnings   — list of warning strings
    """
    warnings: list[str] = []
    plat = current_platform()

    # macOS always native
    if plat == "macos":
        return {"hook_mode": "native", "warnings": warnings}

    # Windows drive letter paths → wsl-bridge
    # e.g. D:\ or C:\
    if re.match(r"^[A-Za-z]:[/\\]", path):
        return {"hook_mode": "wsl-bridge", "warnings": warnings}

    # /mnt/ paths → native but warn about performance
    if path.startswith("/mnt/"):
        warnings.append(
            f"Path '{path}' is on a Windows drive mounted via /mnt/. "
            "For large projects this may cause slow file-watching performance."
        )
        return {"hook_mode": "native", "warnings": warnings}

    # Home or /home/ paths → native
    expanded = str(Path(path).expanduser()) if path.startswith("~") else path
    if expanded.startswith(str(Path.home())) or expanded.startswith("/home/"):
        return {"hook_mode": "native", "warnings": warnings}

    # Default: native
    return {"hook_mode": "native", "warnings": warnings}


def list_tools(config: dict, category: Optional[str] = None) -> list:
    """Return tool dicts from config, optionally filtered by category.

    Args:
        config: Loaded workspace config dict.
        category: Optional filter — 'core' or 'optional'.

    Returns:
        List of tool dicts, each with an added 'name' key.
    """
    tools_raw = config.get("tools") or {}
    result = []
    for name, data in tools_raw.items():
        if not isinstance(data, dict):
            continue
        if category is not None and data.get("category") != category:
            continue
        result.append({"name": name, **data})
    return result


def list_projects(config: dict) -> list:
    """Return project dicts from config.

    Args:
        config: Loaded workspace config dict.

    Returns:
        List of project dicts, each with an added 'name' key.
    """
    projects_raw = config.get("projects") or {}
    result = []
    for name, data in projects_raw.items():
        if not isinstance(data, dict):
            continue
        result.append({"name": name, **data})
    return result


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
    """ovdr-workplace config CLI."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path


@cli.command("validate")
@click.pass_context
def cmd_validate(ctx: click.Context) -> None:
    """Validate workspace.yaml and print any warnings/errors."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    issues = validate_config(config)
    if not issues:
        click.echo("Config is valid. No issues found.")
    else:
        for issue in issues:
            click.echo(issue)


@cli.command("tools")
@click.option(
    "--category",
    default=None,
    type=click.Choice(["core", "optional"]),
    help="Filter by category",
)
@click.pass_context
def cmd_tools(ctx: click.Context, category: Optional[str]) -> None:
    """List tools as JSON."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    tools = list_tools(config, category=category)
    click.echo(json.dumps(tools, ensure_ascii=False, indent=2))


@cli.command("projects")
@click.pass_context
def cmd_projects(ctx: click.Context) -> None:
    """List projects as JSON."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    projects = list_projects(config)
    click.echo(json.dumps(projects, ensure_ascii=False, indent=2))


@cli.command("platform")
def cmd_platform() -> None:
    """Print current platform."""
    click.echo(current_platform())


if __name__ == "__main__":
    cli()
