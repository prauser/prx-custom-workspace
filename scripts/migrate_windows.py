"""
migrate_windows.py — Windows → WSL migration for ovdr-workplace.

Detects an existing Windows installation and migrates tools/projects
to the WSL environment.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import click

# Allow running as `python3 scripts/migrate_windows.py` from project root
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.workspace_config import load_config, save_config, _DEFAULT_CONFIG_PATH
from scripts.install_tools import install_all

# ─────────────────────────────────────────────────────────────────────────────
# Default target directory
# ─────────────────────────────────────────────────────────────────────────────

_DEFAULT_TARGET_DIR = Path.home() / "sbx-work" / "ovdr-workplace"

# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────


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


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────


def find_windows_workspace() -> Path | None:
    """Search for workspace.yaml in common Windows paths via /mnt/.

    Checks:
      - /mnt/c/Users/*/sbx-work/ovdr-workplace/workspace.yaml
      - /mnt/d/sbx-work/ovdr-workplace/workspace.yaml

    Returns:
        First found Path, or None if not found.
    """
    search_patterns = [
        "/mnt/c/Users/*/sbx-work/ovdr-workplace/workspace.yaml",
        "/mnt/d/sbx-work/ovdr-workplace/workspace.yaml",
    ]

    for pattern in search_patterns:
        # Determine the glob root and relative pattern
        # Patterns starting with /mnt/ need to be handled carefully
        # Path.glob requires a base directory; we split at the first wildcard
        if "*" in pattern:
            # Find the first component with a wildcard
            parts = Path(pattern).parts
            base_idx = next(i for i, p in enumerate(parts) if "*" in p)
            base = Path(*parts[:base_idx])
            relative = str(Path(*parts[base_idx:]))
        else:
            p = Path(pattern)
            if p.exists():
                return p
            continue

        if not base.exists():
            continue

        for found in base.glob(relative):
            if found.exists():
                return found

    return None


def _convert_path(windows_path: str) -> str:
    """Convert Windows-style paths to WSL paths.

    Examples:
        D:\\repos\\client  →  /mnt/d/repos/client
        C:\\Users\\foo     →  /mnt/c/Users/foo
        ~/sbx-work/foo    →  expanded home path

    Args:
        windows_path: A Windows-style or home-relative path string.

    Returns:
        WSL-compatible path string.
    """
    path = windows_path

    # Handle ~ expansion first
    if path.startswith("~/") or path == "~":
        return str(Path(path).expanduser())

    # Handle Windows drive letter paths: C:\... or D:/...
    import re
    match = re.match(r"^([A-Za-z]):[/\\](.*)", path)
    if match:
        drive_letter = match.group(1).lower()
        rest = match.group(2).replace("\\", "/")
        if rest:
            return f"/mnt/{drive_letter}/{rest}"
        else:
            return f"/mnt/{drive_letter}"

    return path


def migrate(
    windows_config_path: Path,
    target_dir: Path | None = None,
    dry_run: bool = False,
) -> dict:
    """Migrate a Windows ovdr-workplace installation to WSL.

    Steps:
      1. Load the Windows workspace.yaml.
      2. For each tool with a repo URL: git clone to ~/sbx-work/{name}.
      3. For each tool without repo: copy from Windows path to WSL path.
      4. Copy .env from Windows workspace dir to WSL workspace dir.
      5. Run install_all on the loaded config.
      6. Update workspace.yaml: meta.stage → 'wsl', paths → ~/sbx-work/{name}.
      7. Update project hook_modes to 'native'.

    Args:
        windows_config_path: Path to the Windows workspace.yaml (via /mnt/).
        target_dir: WSL target directory. Defaults to ~/sbx-work/ovdr-workplace.
        dry_run: If True, only report what would happen without making changes.

    Returns:
        Migration report dict with keys:
            cloned, copied, env_copied, installed, config_updated, projects_updated,
            errors, dry_run
    """
    if target_dir is None:
        target_dir = _DEFAULT_TARGET_DIR

    target_dir = Path(target_dir)

    report: dict = {
        "cloned": [],
        "copied": [],
        "env_copied": False,
        "installed": [],
        "config_updated": False,
        "projects_updated": [],
        "errors": [],
        "dry_run": dry_run,
    }

    # Load Windows config
    try:
        windows_config = load_config(windows_config_path)
    except Exception as exc:
        report["errors"].append(f"Failed to load Windows config: {exc}")
        return report

    tools_raw = windows_config.get("tools") or {}
    sbx_work = Path.home() / "sbx-work"

    # Process each tool
    for tool_name, tool_data in tools_raw.items():
        if not isinstance(tool_data, dict):
            continue

        repo_url = tool_data.get("repo")
        windows_tool_path = tool_data.get("path", "")
        wsl_tool_path = sbx_work / tool_name

        if repo_url:
            # git clone to ~/sbx-work/{name}
            if not dry_run:
                if wsl_tool_path.exists():
                    report["cloned"].append({
                        "tool": tool_name,
                        "action": "skipped",
                        "reason": "directory already exists",
                        "path": str(wsl_tool_path),
                    })
                else:
                    result = _run(["git", "clone", repo_url, str(wsl_tool_path)])
                    if result.returncode == 0:
                        report["cloned"].append({
                            "tool": tool_name,
                            "action": "cloned",
                            "path": str(wsl_tool_path),
                            "repo": repo_url,
                        })
                    else:
                        report["errors"].append(
                            f"git clone failed for '{tool_name}': {result.stderr.strip()}"
                        )
            else:
                report["cloned"].append({
                    "tool": tool_name,
                    "action": "would-clone",
                    "path": str(wsl_tool_path),
                    "repo": repo_url,
                })
        else:
            # Copy from Windows path to WSL path
            converted_src = _convert_path(windows_tool_path)
            src_path = Path(converted_src)

            if not dry_run:
                if wsl_tool_path.exists():
                    report["copied"].append({
                        "tool": tool_name,
                        "action": "skipped",
                        "reason": "directory already exists",
                        "path": str(wsl_tool_path),
                    })
                elif src_path.exists():
                    try:
                        shutil.copytree(str(src_path), str(wsl_tool_path))
                        report["copied"].append({
                            "tool": tool_name,
                            "action": "copied",
                            "src": str(src_path),
                            "dst": str(wsl_tool_path),
                        })
                    except Exception as exc:
                        report["errors"].append(
                            f"Failed to copy '{tool_name}' from '{src_path}': {exc}"
                        )
                else:
                    report["errors"].append(
                        f"Source path does not exist for '{tool_name}': {src_path}"
                    )
            else:
                report["copied"].append({
                    "tool": tool_name,
                    "action": "would-copy",
                    "src": converted_src,
                    "dst": str(wsl_tool_path),
                })

    # Copy .env from Windows workspace dir to WSL workspace dir
    windows_env = windows_config_path.parent / ".env"
    wsl_env = target_dir / ".env"

    if not dry_run:
        if windows_env.exists():
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(windows_env), str(wsl_env))
                report["env_copied"] = True
            except Exception as exc:
                report["errors"].append(f"Failed to copy .env: {exc}")
        # env_copied stays False if source doesn't exist
    else:
        report["env_copied"] = windows_env.exists()

    # Build updated config with WSL paths
    updated_config = dict(windows_config)
    updated_meta = dict(updated_config.get("meta") or {})
    updated_meta["stage"] = "wsl"
    updated_config["meta"] = updated_meta

    # Update tool paths to WSL paths
    updated_tools = {}
    for tool_name, tool_data in tools_raw.items():
        if not isinstance(tool_data, dict):
            updated_tools[tool_name] = tool_data
            continue
        updated_tool = dict(tool_data)
        updated_tool["path"] = str(sbx_work / tool_name)
        updated_tools[tool_name] = updated_tool
    updated_config["tools"] = updated_tools

    # Update project hook_modes
    projects_raw = updated_config.get("projects") or {}
    updated_projects = {}
    for proj_name, proj_data in projects_raw.items():
        if not isinstance(proj_data, dict):
            updated_projects[proj_name] = proj_data
            continue
        updated_proj = dict(proj_data)
        updated_proj["hook_mode"] = "native"
        updated_projects[proj_name] = updated_proj
        report["projects_updated"].append(proj_name)
    updated_config["projects"] = updated_projects

    # Run install_all (unless dry run)
    if not dry_run:
        install_results = install_all(updated_config)
        report["installed"] = install_results

        # Save updated config
        target_config_path = target_dir / "workspace.yaml"
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            save_config(target_config_path, updated_config)
            report["config_updated"] = True
        except Exception as exc:
            report["errors"].append(f"Failed to save updated config: {exc}")
    else:
        # In dry run, show what would be installed
        tools_list = list(updated_tools.keys())
        report["installed"] = [{"tool": t, "action": "would-install"} for t in tools_list]
        report["config_updated"] = True  # would update

    return report


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────


@click.command()
@click.option(
    "--from",
    "from_path",
    default=None,
    help="Path to Windows workspace.yaml (auto-detected if omitted)",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Show what would happen without making changes",
)
def cli(from_path: Optional[str], dry_run: bool) -> None:
    """Migrate a Windows ovdr-workplace installation to WSL.

    Auto-detects the Windows workspace.yaml or use --from to specify it.
    Use --dry-run to preview the migration without making changes.
    """
    if from_path:
        windows_config_path = Path(from_path)
        if not windows_config_path.exists():
            click.echo(f"[ERROR] Config file not found: {windows_config_path}", err=True)
            sys.exit(1)
    else:
        windows_config_path = find_windows_workspace()
        if windows_config_path is None:
            click.echo(
                "[ERROR] Could not auto-detect Windows workspace.yaml. "
                "Use --from PATH to specify it.",
                err=True,
            )
            sys.exit(1)
        click.echo(f"Found Windows workspace: {windows_config_path}")

    if dry_run:
        click.echo("[DRY RUN] Showing what would happen:")

    report = migrate(windows_config_path, dry_run=dry_run)
    click.echo(json.dumps(report, ensure_ascii=False, indent=2))

    if report["errors"]:
        sys.exit(1)


if __name__ == "__main__":
    cli()
