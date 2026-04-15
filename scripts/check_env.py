"""
check_env.py — Environment variable validation for workspace tools.

Checks required and optional env vars for each tool in workspace.yaml.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

import click

# Allow running as `python3 scripts/check_env.py` from project root
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.workspace_config import load_config, _DEFAULT_CONFIG_PATH

# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def find_env_file() -> Optional[Path]:
    """Search for a .env file in project root, then home directory.

    Returns:
        Path to the first .env file found, or None if not found.
    """
    # Project root: parent of the directory containing this script
    project_root = _DEFAULT_CONFIG_PATH.parent
    candidate = project_root / ".env"
    if candidate.exists():
        return candidate

    # Home directory
    home_candidate = Path.home() / ".env"
    if home_candidate.exists():
        return home_candidate

    return None


def load_dotenv_file(path: Path) -> dict:
    """Parse a .env file and load values into os.environ.

    Skips empty lines and lines starting with '#'.
    Strips surrounding quotes from values (single or double).

    Args:
        path: Path to the .env file.

    Returns:
        Dict of variable names to values that were loaded.
    """
    loaded: dict[str, str] = {}

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")

            # Skip empty lines and comments
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            # Must contain '='
            if "=" not in line:
                continue

            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()

            # Strip surrounding quotes (single or double)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]

            if key:
                os.environ[key] = value
                loaded[key] = value

    return loaded


def _read_tool_env(tool_path: str) -> dict[str, str]:
    """Read a tool's own .env file and return key-value pairs.

    Does NOT modify os.environ — read-only inspection.

    Args:
        tool_path: Path to the tool directory.

    Returns:
        Dict of variable names to values from the tool's .env file.
    """
    env_file = Path(tool_path) / ".env"
    if not env_file.exists():
        return {}

    values: dict[str, str] = {}
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if key:
                values[key] = value
    except OSError:
        pass
    return values


def check_env(config: dict) -> dict:
    """Check required and optional env vars for every tool in config.

    Checks both os.environ and each tool's own .env file.

    Args:
        config: Loaded workspace config dict.

    Returns:
        Dict with structure:
            {
              "env_file": str | None,
              "tools": {
                "tool-name": {
                  "required": {"VAR": {"set": bool, "current": str}},
                  "optional": {"VAR": {"set": bool, "current": str}},
                  "missing_required": ["VAR1", ...],
                  "missing_optional": ["VAR3", ...],
                }
              },
              "all_ok": bool,
            }
    """
    env_file_path = find_env_file()
    env_file_str = str(env_file_path) if env_file_path is not None else None

    tools_raw = config.get("tools") or {}
    tools_result: dict[str, dict] = {}
    all_ok = True

    for tool_name, tool_data in tools_raw.items():
        if not isinstance(tool_data, dict):
            continue

        requires_env: list[str] = tool_data.get("requires_env") or []
        optional_env: list[str] = tool_data.get("optional_env") or []

        # Read the tool's own .env file
        tool_path = tool_data.get("path", "")
        tool_env = _read_tool_env(tool_path) if tool_path else {}

        required_status: dict[str, dict] = {}
        for var in requires_env:
            # Check os.environ first, then tool's .env
            val = os.environ.get(var) or tool_env.get(var)
            required_status[var] = {"set": val is not None, "current": val or ""}

        optional_status: dict[str, dict] = {}
        for var in optional_env:
            val = os.environ.get(var) or tool_env.get(var)
            optional_status[var] = {"set": val is not None, "current": val or ""}

        missing_required = [v for v, s in required_status.items() if not s["set"]]
        missing_optional = [v for v, s in optional_status.items() if not s["set"]]

        if missing_required:
            all_ok = False

        tools_result[tool_name] = {
            "required": required_status,
            "optional": optional_status,
            "missing_required": missing_required,
            "missing_optional": missing_optional,
        }

    return {
        "env_file": env_file_str,
        "tools": tools_result,
        "all_ok": all_ok,
    }


def suggest_missing(missing_vars: list[str], config: dict) -> str:
    """Format a helpful message for missing environment variables.

    For each var, look up which tool needs it and include the tool's env_guide.

    Args:
        missing_vars: List of variable names that are missing.
        config: Loaded workspace config dict.

    Returns:
        Multi-line string with var name, tool name, and guide.
    """
    if not missing_vars:
        return ""

    tools_raw = config.get("tools") or {}

    # Build a map: var_name -> (tool_name, env_guide)
    var_info: dict[str, tuple[str, Optional[str]]] = {}
    for tool_name, tool_data in tools_raw.items():
        if not isinstance(tool_data, dict):
            continue
        env_guide = tool_data.get("env_guide")
        for var in (tool_data.get("requires_env") or []) + (tool_data.get("optional_env") or []):
            if var not in var_info:
                var_info[var] = (tool_name, env_guide)

    lines: list[str] = []
    for var in missing_vars:
        tool_name, env_guide = var_info.get(var, ("unknown", None))
        lines.append(f"{var} — required by {tool_name}")
        if env_guide:
            lines.append(f"  Get it from: {env_guide}")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Report rendering
# ─────────────────────────────────────────────────────────────────────────────

def _render_report(result: dict, env_file_loaded: bool) -> str:
    """Render a human-readable report from check_env result.

    Args:
        result: The dict returned by check_env().
        env_file_loaded: Whether the .env file was loaded during this run.

    Returns:
        Formatted string for terminal output.
    """
    lines: list[str] = []
    lines.append("Environment Variables Check")
    lines.append("===========================")
    lines.append("")

    env_file = result.get("env_file")
    if env_file:
        status = "(loaded)" if env_file_loaded else "(found, not loaded)"
        lines.append(f".env file: {env_file} {status}")
    else:
        lines.append(".env file: not found")
    lines.append("")

    tools = result.get("tools") or {}
    if not tools:
        lines.append("No tools with environment variable requirements.")
        return "\n".join(lines)

    for tool_name, tool_status in tools.items():
        required = tool_status.get("required") or {}
        optional = tool_status.get("optional") or {}

        # Skip tools with no env vars defined
        if not required and not optional:
            continue

        lines.append(f"{tool_name}:")

        for var, info in required.items():
            if info["set"]:
                lines.append(f"  \u2713 {var}")
            else:
                lines.append(f"  \u2717 {var} \u2014 required")

        for var, info in optional.items():
            if info["set"]:
                lines.append(f"  \u2713 {var}")
            else:
                lines.append(f"  \u25cb {var} \u2014 optional")

        lines.append("")

    all_ok = result.get("all_ok", False)
    if all_ok:
        lines.append("All required environment variables are set.")
    else:
        lines.append("Some required environment variables are missing.")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

@click.command()
@click.option(
    "--config",
    "config_path",
    default=None,
    help="Path to workspace.yaml (default: project root)",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    default=False,
    help="Output JSON instead of human-readable report",
)
@click.option(
    "--load-env",
    "load_env",
    is_flag=True,
    default=False,
    help="Explicitly load .env file before checking",
)
@click.option(
    "--no-load-env",
    "no_load_env",
    is_flag=True,
    default=False,
    help="Skip loading .env file",
)
def cli(
    config_path: Optional[str],
    output_json: bool,
    load_env: bool,
    no_load_env: bool,
) -> None:
    """Check environment variables for all workspace tools."""
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    # Determine whether to load .env
    # Default: load .env (unless --no-load-env)
    should_load = not no_load_env  # True by default, False if --no-load-env
    # --load-env flag is explicit but same as default; --no-load-env wins
    if load_env and no_load_env:
        click.echo("[ERROR] Cannot use --load-env and --no-load-env together", err=True)
        sys.exit(1)

    env_file_loaded = False
    if should_load:
        env_file = find_env_file()
        if env_file:
            load_dotenv_file(env_file)
            env_file_loaded = True

    result = check_env(config)

    if output_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        report = _render_report(result, env_file_loaded=env_file_loaded)
        click.echo(report)

    if not result.get("all_ok"):
        sys.exit(1)


if __name__ == "__main__":
    cli()
