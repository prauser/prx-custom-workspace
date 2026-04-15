"""
install_tools.py — Tool lifecycle manager: install, remove, update, status.

Manages installation of tools listed in workspace.yaml using pip (or uv pip).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import click

# Allow running as `python3 scripts/install_tools.py` from project root
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.workspace_config import load_config, list_tools

# ─────────────────────────────────────────────────────────────────────────────
# Default path
# ─────────────────────────────────────────────────────────────────────────────

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "workspace.yaml"

# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────

_pip_cmd_cache: list[str] | None = None


def _pip_cmd() -> list[str]:
    """Return ['uv', 'pip'] if uv is available, else ['pip']."""
    global _pip_cmd_cache
    if _pip_cmd_cache is None:
        if shutil.which("uv"):
            _pip_cmd_cache = ["uv", "pip"]
        else:
            _pip_cmd_cache = ["pip"]
    return _pip_cmd_cache


def _run(cmd: list[str], cwd: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess:
    """Run a subprocess, capturing output. Does NOT raise on non-zero exit."""
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            args=cmd, returncode=-1, stdout="", stderr=f"Command timed out after {timeout}s"
        )


def _parse_pip_show(output: str) -> dict[str, str]:
    """Parse `pip show` key: value lines into a dict."""
    result: dict[str, str] = {}
    for line in output.splitlines():
        if ": " in line:
            key, _, value = line.partition(": ")
            result[key.strip()] = value.strip()
    return result


def _get_tool_config(name: str, config: dict) -> dict | None:
    """Look up a single tool by name in config. Returns dict with 'name' key or None."""
    tools_raw = config.get("tools") or {}
    data = tools_raw.get(name)
    if data is None or not isinstance(data, dict):
        return None
    return {"name": name, **data}


def _detect_current_branch(repo_path: str) -> str | None:
    """Return the current git branch name, or None on failure."""
    result = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_path)
    if result.returncode == 0:
        branch = result.stdout.strip()
        return branch if branch else None
    return None


def _detect_upstream(repo_path: str) -> str | None:
    """Return the upstream ref for the current branch, or None if not configured."""
    # Try @{upstream}
    result = _run(
        ["git", "rev-parse", "--abbrev-ref", "@{upstream}"],
        cwd=repo_path,
    )
    if result.returncode == 0:
        upstream = result.stdout.strip()
        if upstream:
            return upstream

    # Fallback: origin/{branch}
    branch = _detect_current_branch(repo_path)
    if branch:
        # Check if origin remote exists
        remote_result = _run(["git", "remote"], cwd=repo_path)
        if remote_result.returncode == 0 and "origin" in remote_result.stdout.split():
            return f"origin/{branch}"

    return None


def _has_pyproject(tool_path: str) -> bool:
    """Return True if pyproject.toml exists in the tool directory."""
    return (Path(tool_path) / "pyproject.toml").exists()


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def get_status(config: dict) -> list[dict]:
    """Return status for all tools in config.

    Each entry contains:
        name, category, status, dir_exists, pip_installed,
        entry_point, entry_point_available, installed_version,
        path, has_repo_url, has_pyproject
    """
    tools = list_tools(config)
    results = []

    for tool in tools:
        name = tool["name"]
        path = tool.get("path", "")
        entry_point = tool.get("entry_point", "")
        category = tool.get("category", "")
        repo_url = tool.get("repo", None)

        dir_exists = Path(path).exists() if path else False
        has_pyproject_file = _has_pyproject(path) if dir_exists else False
        has_repo_url = bool(repo_url)

        # Check pip installed
        pip_show_result = _run(["pip", "show", name])
        pip_installed = pip_show_result.returncode == 0
        installed_version: str | None = None
        if pip_installed:
            parsed = _parse_pip_show(pip_show_result.stdout)
            installed_version = parsed.get("Version")

        # Check entry point
        entry_point_available = bool(shutil.which(entry_point)) if entry_point else False

        # Derive status
        if pip_installed and entry_point_available:
            status = "installed"
        elif pip_installed and not entry_point_available:
            status = "installed-no-entrypoint"
        elif dir_exists and not pip_installed:
            status = "dir-exists"
        elif not dir_exists and not has_repo_url and not has_pyproject_file:
            status = "not-installable"
        else:
            status = "not-installed"

        results.append({
            "name": name,
            "category": category,
            "status": status,
            "dir_exists": dir_exists,
            "pip_installed": pip_installed,
            "entry_point": entry_point,
            "entry_point_available": entry_point_available,
            "installed_version": installed_version,
            "path": path,
            "has_repo_url": has_repo_url,
            "has_pyproject": has_pyproject_file,
        })

    return results


def install_tool(name: str, config: dict) -> dict:
    """Install a single tool by name.

    Returns:
        {"ok": bool, "name": str, "message": str}
    """
    # a. Look up tool in config
    tool = _get_tool_config(name, config)
    if tool is None:
        return {"ok": False, "name": name, "message": f"Tool '{name}' not found in config"}

    path = tool.get("path", "")
    entry_point = tool.get("entry_point", "")
    repo_url = tool.get("repo", None)
    post_install_test = tool.get("post_install_test", None)

    # b. Check already installed
    pip_show = _run(["pip", "show", name])
    if pip_show.returncode == 0:
        return {"ok": True, "name": name, "message": f"Already installed: {name}"}

    # c. If dir doesn't exist and we have a repo URL → git clone
    if not Path(path).exists():
        if repo_url:
            clone_result = _run(["git", "clone", repo_url, path])
            if clone_result.returncode != 0:
                return {
                    "ok": False,
                    "name": name,
                    "message": f"git clone failed: {clone_result.stderr.strip()}",
                }
        else:
            # d. No dir and no repo URL → error
            return {
                "ok": False,
                "name": name,
                "message": f"Directory does not exist and no repo URL configured for '{name}'",
            }

    # e. Dir exists but no pyproject.toml → error
    if not _has_pyproject(path):
        return {
            "ok": False,
            "name": name,
            "message": f"No pyproject.toml found in '{path}'",
        }

    # f. pip install -e path
    install_result = _run(_pip_cmd() + ["install", "-e", path])
    if install_result.returncode != 0:
        return {
            "ok": False,
            "name": name,
            "message": f"pip install failed: {install_result.stderr.strip()}",
        }

    warnings: list[str] = []

    # g. Check entry_point available
    if entry_point and not shutil.which(entry_point):
        warnings.append(f"Entry point '{entry_point}' not found in PATH after install")

    # h. Run post_install_test if configured
    if post_install_test:
        test_cmd = post_install_test.split()
        test_result = _run(test_cmd)
        if test_result.returncode != 0:
            warnings.append(f"post_install_test failed: {post_install_test}")

    # i. Return success
    msg = f"Successfully installed: {name}"
    if warnings:
        msg += " (warnings: " + "; ".join(warnings) + ")"
    return {"ok": True, "name": name, "message": msg}


def remove_tool(name: str, config: dict) -> dict:
    """Uninstall a tool via pip. Does NOT delete the source directory.

    Returns:
        {"ok": bool, "name": str, "message": str}
    """
    tool = _get_tool_config(name, config)
    if tool is None:
        return {"ok": False, "name": name, "message": f"Tool '{name}' not found in config"}

    pip_show = _run(["pip", "show", name])
    if pip_show.returncode != 0:
        return {"ok": True, "name": name, "message": f"'{name}' is not installed, nothing to remove"}

    cmd = _pip_cmd()
    if cmd[0] == "uv":
        # uv pip uninstall does not need -y
        uninstall_cmd = cmd + ["uninstall", name]
    else:
        uninstall_cmd = cmd + ["uninstall", "-y", name]

    result = _run(uninstall_cmd)
    if result.returncode != 0:
        return {
            "ok": False,
            "name": name,
            "message": f"pip uninstall failed: {result.stderr.strip()}",
        }

    return {"ok": True, "name": name, "message": f"Successfully removed: {name}"}


def update_tool(name: str, config: dict) -> dict:
    """Update a tool: git pull + pip install -e.

    Returns:
        {"ok": bool, "name": str, "message": str}
    """
    tool = _get_tool_config(name, config)
    if tool is None:
        return {"ok": False, "name": name, "message": f"Tool '{name}' not found in config"}

    path = tool.get("path", "")

    # a. Check dir exists
    if not Path(path).exists():
        return {
            "ok": False,
            "name": name,
            "message": f"Directory does not exist: '{path}'",
        }

    # b. Check git remote
    remote_result = _run(["git", "remote", "-v"], cwd=path)
    if remote_result.returncode != 0 or not remote_result.stdout.strip():
        return {
            "ok": False,
            "name": name,
            "message": f"No git remote configured for '{name}'",
        }

    # c. Check dirty tree
    status_result = _run(["git", "status", "--porcelain"], cwd=path)
    if status_result.returncode != 0:
        return {
            "ok": False,
            "name": name,
            "message": f"git status failed: {status_result.stderr.strip()}",
        }
    if status_result.stdout.strip():
        return {
            "ok": False,
            "name": name,
            "message": f"Uncommitted changes in '{path}'. Please commit or stash before updating.",
        }

    # d. git pull
    pull_result = _run(["git", "pull"], cwd=path)
    if pull_result.returncode != 0:
        return {
            "ok": False,
            "name": name,
            "message": f"git pull failed: {pull_result.stderr.strip()}",
        }

    # e. If pyproject.toml exists, pip install -e
    if _has_pyproject(path):
        install_result = _run(_pip_cmd() + ["install", "-e", path])
        if install_result.returncode != 0:
            return {
                "ok": False,
                "name": name,
                "message": f"pip install -e failed after pull: {install_result.stderr.strip()}",
            }

    return {"ok": True, "name": name, "message": f"Successfully updated: {name}"}


def install_all(config: dict, include_optional: bool = False) -> list[dict]:
    """Install all tools (core, and optionally optional category).

    Args:
        config: Loaded workspace config.
        include_optional: If True, also install optional tools.

    Returns:
        List of result dicts from install_tool.
    """
    category = None if include_optional else "core"
    tools = list_tools(config, category=category)
    results: list[dict] = []
    for tool in tools:
        result = install_tool(tool["name"], config)
        results.append(result)
    return results


def check_updates(config: dict) -> list[dict]:
    """Check each tool with a git dir + remote for available updates.

    Returns:
        List of dicts: name, current_branch, upstream, commits_behind, update_available
    """
    tools = list_tools(config)
    results: list[dict] = []

    for tool in tools:
        name = tool["name"]
        path = tool.get("path", "")

        # Skip if dir doesn't exist
        if not Path(path).exists():
            continue

        # Skip if not a git repo
        git_dir = _run(["git", "rev-parse", "--git-dir"], cwd=path)
        if git_dir.returncode != 0:
            continue

        # Detect upstream
        upstream = _detect_upstream(path)
        if not upstream:
            continue

        # git fetch origin
        _run(["git", "fetch", "origin"], cwd=path)

        # git rev-list HEAD..upstream --count
        commits_result = _run(
            ["git", "rev-list", f"HEAD..{upstream}", "--count"],
            cwd=path,
        )
        commits_behind = 0
        if commits_result.returncode == 0:
            try:
                commits_behind = int(commits_result.stdout.strip())
            except ValueError:
                commits_behind = 0

        current_branch = _detect_current_branch(path)

        results.append({
            "name": name,
            "current_branch": current_branch,
            "upstream": upstream,
            "commits_behind": commits_behind,
            "update_available": commits_behind > 0,
        })

    return results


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
    """ovdr-workplace tool lifecycle CLI."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path


@cli.command("status")
@click.pass_context
def cmd_status(ctx: click.Context) -> None:
    """Show status of all tools as JSON."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    result = get_status(config)
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))


@cli.command("install")
@click.argument("name", required=False)
@click.option("--all", "install_all_flag", is_flag=True, default=False, help="Install all tools")
@click.option("--core", "install_core_flag", is_flag=True, default=False, help="Install core tools only")
@click.pass_context
def cmd_install(
    ctx: click.Context,
    name: Optional[str],
    install_all_flag: bool,
    install_core_flag: bool,
) -> None:
    """Install a tool by NAME, or --all / --core to install multiple."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    if install_all_flag:
        results = install_all(config, include_optional=True)
        click.echo(json.dumps(results, ensure_ascii=False, indent=2))
    elif install_core_flag:
        results = install_all(config, include_optional=False)
        click.echo(json.dumps(results, ensure_ascii=False, indent=2))
    elif name:
        result = install_tool(name, config)
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo("[ERROR] Provide a tool NAME, --all, or --core", err=True)
        sys.exit(1)


@cli.command("remove")
@click.argument("name")
@click.pass_context
def cmd_remove(ctx: click.Context, name: str) -> None:
    """Remove (uninstall) a tool by NAME."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    result = remove_tool(name, config)
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))


@cli.command("update")
@click.argument("name", required=False)
@click.option("--all", "update_all_flag", is_flag=True, default=False, help="Update all installed tools")
@click.pass_context
def cmd_update(
    ctx: click.Context,
    name: Optional[str],
    update_all_flag: bool,
) -> None:
    """Update a tool by NAME, or --all to update all installed tools."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    if update_all_flag:
        tools = list_tools(config)
        results = []
        for tool in tools:
            result = update_tool(tool["name"], config)
            results.append(result)
        click.echo(json.dumps(results, ensure_ascii=False, indent=2))
    elif name:
        result = update_tool(name, config)
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo("[ERROR] Provide a tool NAME or --all", err=True)
        sys.exit(1)


@cli.command("check-updates")
@click.pass_context
def cmd_check_updates(ctx: click.Context) -> None:
    """Check for available updates across all tools (JSON output)."""
    config_path = ctx.obj.get("config_path")
    try:
        config = load_config(config_path)
    except FileNotFoundError as exc:
        click.echo(f"[ERROR] Config file not found: {exc}", err=True)
        sys.exit(1)

    result = check_updates(config)
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli()
