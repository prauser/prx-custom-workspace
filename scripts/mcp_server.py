"""
MCP Server for ovdr-workplace.
Provides tool discovery and help for workspace CLI tools.
"""
import subprocess
import sys
import os
import shutil
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from mcp.server.fastmcp import FastMCP
from scripts.workspace_config import load_config, list_tools as _list_tools_from_config
from scripts.check_env import check_env

mcp = FastMCP("ovdr-workspace")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

_FALLBACK_DESCRIPTIONS = {
    "jira-tools": "Jira/Confluence CLI (issues, sprint reports, wiki)",
    "slack-tools": "Slack CLI (search, history, channels, post, reply)",
    "agentlens": "Agent observability and tracing",
    "s3-tools": "MinIO S3 storage (ls, find, get, put)",
}

_DESTRUCTIVE_KEYWORDS = {"delete", "remove"}

_BEHAVIORAL_INSTRUCTIONS = """\
Use tool_help("tool-name") to see full usage and subcommands.
Run tools directly via bash, e.g.: jira-tools search "project = OVDR"

If the requested task doesn't match any tool above,
inform the user — do not install or search for external tools."""


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _is_pip_installed(name: str) -> bool:
    """Return True if the package is installed according to pip."""
    try:
        result = subprocess.run(
            ["pip", "show", name],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.returncode == 0
    except Exception:
        return False


def _run_help(cmd_parts: list[str]) -> str | None:
    """Run a command with --help and return stdout, or None on failure."""
    try:
        result = subprocess.run(
            cmd_parts,
            capture_output=True,
            text=True,
            timeout=5,
        )
        output = result.stdout.strip() or result.stderr.strip()
        return output if output else None
    except Exception:
        return None


def _extract_first_description_line(help_text: str) -> str | None:
    """Extract the first meaningful non-empty description line from --help output.

    Skips lines that are just the tool name/invocation and common headers like
    'Usage:', 'Options:', etc.
    """
    skip_prefixes = ("usage:", "options:", "commands:", "arguments:", "error:")
    for line in help_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        lower = stripped.lower()
        if any(lower.startswith(p) for p in skip_prefixes):
            continue
        # Skip lines that look like usage lines (start with the binary name or
        # contain only special chars)
        if lower.startswith("usage") or stripped.startswith("-"):
            continue
        return stripped
    return None


def _get_tool_description(name: str, entry_point: str, installed: bool) -> str:
    """Return a one-line description for a tool."""
    if installed:
        ep_path = shutil.which(entry_point)
        if ep_path:
            help_out = _run_help([entry_point, "--help"])
            if help_out:
                desc = _extract_first_description_line(help_out)
                if desc:
                    return desc
    return _FALLBACK_DESCRIPTIONS.get(name, f"{name} CLI tool")


def _check_tool_installed(name: str, entry_point: str) -> tuple[bool, bool]:
    """Return (pip_installed, entry_point_available)."""
    pip_installed = _is_pip_installed(name)
    ep_available = bool(shutil.which(entry_point)) if entry_point else False
    return pip_installed, ep_available


def _load_workspace_config() -> dict:
    """Load the workspace config, returning empty dict on failure."""
    try:
        return load_config()
    except Exception:
        return {}


# ─────────────────────────────────────────────────────────────────────────────
# MCP Tools
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
def list_tools() -> str:
    """List all available workspace CLI tools and their status."""
    config = _load_workspace_config()
    tools = _list_tools_from_config(config)

    if not tools:
        return "No tools configured in workspace.yaml.\n\n" + _BEHAVIORAL_INSTRUCTIONS

    lines = ["Available workspace tools:", ""]

    # Compute column widths for alignment
    max_name_len = max((len(t["name"]) for t in tools), default=10)
    max_status_len = len("[not installed]")

    for tool in tools:
        name = tool["name"]
        entry_point = tool.get("entry_point", name)

        pip_installed, ep_available = _check_tool_installed(name, entry_point)
        installed = pip_installed and ep_available

        status_str = "[installed]" if installed else "[not installed]"
        desc = _get_tool_description(name, entry_point, installed)

        # Format: "  name    [status]    description"
        name_col = name.ljust(max_name_len)
        status_col = status_str.ljust(max_status_len)
        lines.append(f"  {name_col}  {status_col}  {desc}")

    lines.append("")
    lines.append(_BEHAVIORAL_INSTRUCTIONS)
    return "\n".join(lines)


@mcp.tool()
def tool_help(name: str) -> str:
    """Get detailed usage information for a specific workspace tool."""
    # Split name into tool name and optional subcommand
    parts = name.strip().split(None, 1)
    tool_name = parts[0]
    subcommand = parts[1] if len(parts) > 1 else None

    # Look up tool in config
    config = _load_workspace_config()
    tools = _list_tools_from_config(config)
    tool_data = next((t for t in tools if t["name"] == tool_name), None)

    if tool_data is None:
        return (
            f"Tool '{tool_name}' is not installed.\n"
            f"Install with: bash setup.sh --only {tool_name}"
        )

    entry_point = tool_data.get("entry_point", tool_name)

    # Check if installed
    pip_installed, ep_available = _check_tool_installed(tool_name, entry_point)
    if not pip_installed:
        return (
            f"Tool '{tool_name}' is not installed.\n"
            f"Install with: bash setup.sh --only {tool_name}"
        )

    # Build command to run
    if subcommand:
        cmd = [entry_point] + subcommand.split() + ["--help"]
    else:
        cmd = [entry_point, "--help"]

    # Run --help
    help_text = _run_help(cmd)
    if not help_text:
        help_text = f"(No help output from `{' '.join(cmd)}`)"

    # Check required env vars
    env_result = check_env(config)
    tool_env = env_result.get("tools", {}).get(tool_name, {})
    missing_required = tool_env.get("missing_required", [])

    output_parts = []

    # Prepend missing env var warning if needed
    if missing_required:
        # Build env_guide lookup from config
        env_guide = tool_data.get("env_guide")
        warning_lines = [
            "\u26a0 Missing required environment variables:"
        ]
        for var in missing_required:
            if env_guide:
                warning_lines.append(f"  {var} \u2014 Get it from: {env_guide}")
            else:
                warning_lines.append(f"  {var}")
        warning_lines.append("")
        warning_lines.append("Ask the user to configure these before running this tool.")
        output_parts.append("\n".join(warning_lines))

    output_parts.append(help_text)

    # Append destructive command warning if help text mentions delete/remove
    help_lower = help_text.lower()
    if any(kw in help_lower for kw in _DESTRUCTIVE_KEYWORDS):
        output_parts.append(
            "\u26a0 Destructive commands (delete, remove): Always confirm with user before running."
        )

    return "\n\n".join(output_parts)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
