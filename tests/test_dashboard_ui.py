"""Tests for scripts/dashboard/index.html — structure and content checks."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

HTML_PATH = Path(__file__).resolve().parent.parent / "scripts" / "dashboard" / "index.html"

# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def read_html() -> str:
    return HTML_PATH.read_text(encoding="utf-8")


class StructureChecker(HTMLParser):
    """Minimal HTML well-formedness checker."""

    VOID = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__()
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.tags_seen: set[str] = set()

    def handle_starttag(self, tag, attrs):
        self.tags_seen.add(tag)
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        else:
            top = self.stack[-1] if self.stack else "empty"
            self.errors.append(f"Unexpected </{tag}>, stack top: {top}")

    @property
    def unclosed(self) -> list[str]:
        return self.stack


# ──────────────────────────────────────────────────────────────────────────────
# Existence
# ──────────────────────────────────────────────────────────────────────────────

class TestFileExists:
    def test_index_html_exists(self):
        assert HTML_PATH.exists(), f"index.html not found at {HTML_PATH}"

    def test_index_html_is_file(self):
        assert HTML_PATH.is_file()

    def test_index_html_not_empty(self):
        assert HTML_PATH.stat().st_size > 0


# ──────────────────────────────────────────────────────────────────────────────
# HTML well-formedness
# ──────────────────────────────────────────────────────────────────────────────

class TestHtmlStructure:
    def test_no_tag_mismatch_errors(self):
        checker = StructureChecker()
        checker.feed(read_html())
        assert checker.errors == [], f"Tag mismatches: {checker.errors}"

    def test_no_unclosed_tags(self):
        checker = StructureChecker()
        checker.feed(read_html())
        # Allow <html> and <body> to be "unclosed" since the parser won't see
        # implied close; the important structural tags must be balanced
        remaining = [t for t in checker.unclosed if t not in ("html", "body")]
        assert remaining == [], f"Unclosed tags: {remaining}"

    def test_has_doctype(self):
        html = read_html()
        assert html.strip().lower().startswith("<!doctype html"), "Missing DOCTYPE"

    def test_has_charset_meta(self):
        html = read_html()
        assert 'charset' in html.lower(), "Missing charset meta tag"

    def test_has_title(self):
        html = read_html()
        assert '<title>' in html.lower(), "Missing <title>"

    def test_has_viewport_meta(self):
        html = read_html()
        assert 'viewport' in html, "Missing viewport meta"


# ──────────────────────────────────────────────────────────────────────────────
# No external dependencies
# ──────────────────────────────────────────────────────────────────────────────

class TestNoCDNDependencies:
    EXTERNAL_PATTERNS = [
        r'https?://',          # any http(s) URL
        r'cdn\.jsdelivr',
        r'unpkg\.com',
        r'cdnjs\.cloudflare',
        r'googleapis\.com',
        r'bootstrapcdn',
    ]

    def test_no_external_script_src(self):
        html = read_html()
        # Find all <script src="...">
        matches = re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE)
        external = [m for m in matches if m.startswith('http')]
        assert external == [], f"External script sources found: {external}"

    def test_no_external_link_href(self):
        html = read_html()
        # Find <link rel="stylesheet" href="...">
        matches = re.findall(r'<link[^>]+href=["\']([^"\']+)["\']', html, re.IGNORECASE)
        external = [m for m in matches if m.startswith('http')]
        assert external == [], f"External link hrefs found: {external}"

    def test_no_cdn_imports_in_style(self):
        html = read_html()
        assert 'googleapis.com' not in html
        assert 'jsdelivr' not in html
        assert 'unpkg.com' not in html


# ──────────────────────────────────────────────────────────────────────────────
# CSS Variables
# ──────────────────────────────────────────────────────────────────────────────

class TestCSSVariables:
    REQUIRED_VARS = [
        '--bg', '--surface', '--primary', '--accent', '--text',
        '--text-muted', '--success', '--warning', '--error', '--info',
    ]

    def test_css_variables_present(self):
        html = read_html()
        for var in self.REQUIRED_VARS:
            assert var in html, f"Missing CSS variable: {var}"

    def test_root_block_present(self):
        html = read_html()
        assert ':root' in html, "Missing :root CSS block"

    def test_dark_theme_bg_color(self):
        html = read_html()
        # --bg should be a dark color (e.g. #1a1a2e)
        match = re.search(r'--bg\s*:\s*(#[0-9a-fA-F]{6})', html)
        assert match is not None, "--bg value not found"
        hex_val = match.group(1).lower()
        r = int(hex_val[1:3], 16)
        g = int(hex_val[3:5], 16)
        b = int(hex_val[5:7], 16)
        brightness = (r + g + b) / 3
        assert brightness < 100, f"--bg ({hex_val}) does not look dark (brightness={brightness:.0f})"


# ──────────────────────────────────────────────────────────────────────────────
# Tab structure
# ──────────────────────────────────────────────────────────────────────────────

class TestTabStructure:
    TABS = ['tools', 'projects', 'env', 'config']

    def test_has_four_nav_tabs(self):
        html = read_html()
        # nav should contain at least 4 buttons
        nav_match = re.search(r'<nav>(.*?)</nav>', html, re.DOTALL)
        assert nav_match, "No <nav> block found"
        nav_html = nav_match.group(1)
        buttons = re.findall(r'<button', nav_html, re.IGNORECASE)
        assert len(buttons) >= 4, f"Expected >=4 nav buttons, found {len(buttons)}"

    def test_tab_panes_exist(self):
        html = read_html()
        for tab in self.TABS:
            assert f'id="tab-{tab}"' in html or f"id='tab-{tab}'" in html, \
                f"Missing tab pane: tab-{tab}"

    def test_switch_tab_function_defined(self):
        html = read_html()
        assert 'function switchTab' in html, "switchTab() function not found"

    def test_tools_tab_active_by_default(self):
        html = read_html()
        # tab-tools should have class active
        assert re.search(r'id=["\']tab-tools["\'][^>]*class=["\'][^"\']*active', html) or \
               re.search(r'class=["\'][^"\']*active[^"\']*["\'][^>]*id=["\']tab-tools["\']', html) or \
               'tab-tools" class="tab-pane active"' in html or \
               "tab-tools' class='tab-pane active'" in html, \
               "tab-tools should be active by default"


# ──────────────────────────────────────────────────────────────────────────────
# JS Architecture
# ──────────────────────────────────────────────────────────────────────────────

class TestJSArchitecture:
    REQUIRED_FUNCTIONS = [
        'function switchTab',
        'function api',
        'function pollTask',
        'function loadTools',
        'function loadProjects',
        'function loadEnv',
        'function loadConfig',
        'function toast',
    ]

    def test_required_functions_exist(self):
        html = read_html()
        for fn in self.REQUIRED_FUNCTIONS:
            assert fn in html, f"Missing JS function: {fn}"

    def test_fetch_api_used(self):
        html = read_html()
        assert 'fetch(' in html, "fetch() not found in JS"

    def test_api_function_uses_fetch(self):
        html = read_html()
        # The api helper should call fetch
        api_block = re.search(
            r'async function api\s*\([^)]*\)\s*\{(.*?)^  \}',
            html, re.DOTALL | re.MULTILINE
        )
        assert api_block is not None or 'fetch(' in html, \
            "api() function should use fetch()"

    def test_poll_task_uses_set_interval(self):
        html = read_html()
        assert 'setInterval' in html, "pollTask should use setInterval"
        assert 'clearInterval' in html, "pollTask should use clearInterval"

    def test_toast_auto_dismiss(self):
        html = read_html()
        assert 'setTimeout' in html, "Toast should use setTimeout for auto-dismiss"


# ──────────────────────────────────────────────────────────────────────────────
# API endpoints referenced
# ──────────────────────────────────────────────────────────────────────────────

class TestAPIEndpoints:
    # Endpoints that appear as literal strings in the HTML
    LITERAL_ENDPOINTS = [
        '/api/tools',
        '/api/tools/install',
        '/api/tools/updates',
        '/api/tasks/',
        '/api/projects',
        '/api/env',
        '/api/platform',
        '/api/deploy-config',
    ]

    def test_all_endpoints_referenced(self):
        html = read_html()
        for endpoint in self.LITERAL_ENDPOINTS:
            assert endpoint in html, f"API endpoint not referenced: {endpoint}"

    def test_tool_action_endpoint_pattern(self):
        """install/remove/update share a dynamic endpoint path via template literal."""
        html = read_html()
        # The implementation uses `/api/tools/${action}` as a single parameterized call
        assert '/api/tools/${action}' in html or "'/api/tools/' + action" in html or \
               '`/api/tools/${action}`' in html, \
               "Expected parameterized /api/tools/{action} endpoint pattern"


# ──────────────────────────────────────────────────────────────────────────────
# Tab 1: Tools
# ──────────────────────────────────────────────────────────────────────────────

class TestToolsTab:
    def test_load_tools_function(self):
        html = read_html()
        assert 'async function loadTools' in html

    def test_install_action_defined(self):
        html = read_html()
        # install should POST to /api/tools/install
        assert '/api/tools/install' in html

    def test_remove_action_defined(self):
        html = read_html()
        # remove is dispatched via the shared toolAction() function using a template literal
        assert 'remove' in html and ('toolAction' in html or '/api/tools/${action}' in html)

    def test_update_action_defined(self):
        html = read_html()
        assert '/api/tools/update' in html

    def test_check_updates_button(self):
        html = read_html()
        assert 'checkUpdates' in html or 'check-updates' in html or 'Check Updates' in html

    def test_install_all_button(self):
        html = read_html()
        assert 'Install All' in html

    def test_status_badge_classes(self):
        html = read_html()
        assert 'badge-installed' in html
        assert 'badge-not-installed' in html

    def test_poll_task_called_on_install(self):
        html = read_html()
        assert 'pollTask' in html, "pollTask() should be called for install operations"


# ──────────────────────────────────────────────────────────────────────────────
# Tab 2: Projects
# ──────────────────────────────────────────────────────────────────────────────

class TestProjectsTab:
    def test_load_projects_function(self):
        html = read_html()
        assert 'async function loadProjects' in html

    def test_add_project_form_inputs(self):
        html = read_html()
        assert 'new-proj-name' in html, "Missing project name input"
        assert 'new-proj-path' in html, "Missing project path input"
        assert 'new-proj-tools' in html, "Missing project tools input"

    def test_add_project_button(self):
        html = read_html()
        assert 'addProject' in html or 'Add Project' in html

    def test_setup_hooks_action(self):
        html = read_html()
        assert '/api/projects' in html
        assert 'setup' in html.lower()

    def test_remove_project_action(self):
        html = read_html()
        assert 'removeProject' in html or 'DELETE' in html


# ──────────────────────────────────────────────────────────────────────────────
# Tab 3: Environment
# ──────────────────────────────────────────────────────────────────────────────

class TestEnvTab:
    def test_load_env_function(self):
        html = read_html()
        assert 'async function loadEnv' in html

    def test_edit_env_button(self):
        html = read_html()
        assert 'Edit .env' in html

    def test_env_modal_exists(self):
        html = read_html()
        assert 'modal' in html.lower(), "No modal found"
        assert 'textarea' in html.lower(), "Modal should contain textarea"

    def test_env_modal_save_posts_to_api(self):
        html = read_html()
        assert '/api/env' in html
        assert 'saveEnv' in html or 'save' in html.lower()

    def test_env_status_icons(self):
        html = read_html()
        # Icon classes for env var status
        assert 'icon-ok' in html or 'icon-miss' in html, "Missing env status icon classes"

    def test_close_env_modal_function(self):
        html = read_html()
        assert 'closeEnvModal' in html or 'close' in html.lower()


# ──────────────────────────────────────────────────────────────────────────────
# Tab 4: Config
# ──────────────────────────────────────────────────────────────────────────────

class TestConfigTab:
    def test_load_config_function(self):
        html = read_html()
        assert 'async function loadConfig' in html

    def test_deploy_config_button(self):
        html = read_html()
        assert 'Deploy Claude Config' in html

    def test_validate_config_button(self):
        html = read_html()
        assert 'Validate Config' in html or 'validateConfig' in html

    def test_platform_info_displayed(self):
        html = read_html()
        assert '/api/platform' in html

    def test_deploy_config_posts(self):
        html = read_html()
        assert '/api/deploy-config' in html


# ──────────────────────────────────────────────────────────────────────────────
# Toast & Loading states
# ──────────────────────────────────────────────────────────────────────────────

class TestUXFeatures:
    def test_toast_container(self):
        html = read_html()
        assert 'toast-container' in html, "Missing toast container"

    def test_toast_function_with_types(self):
        html = read_html()
        assert 'toast(' in html
        # Should support at least success and error types
        assert "'success'" in html or '"success"' in html
        assert "'error'" in html or '"error"' in html

    def test_spinner_css(self):
        html = read_html()
        assert 'spinner' in html, "Missing spinner CSS/class"
        assert '@keyframes spin' in html or 'animation' in html

    def test_loading_state_shown(self):
        html = read_html()
        assert 'loading' in html.lower()
        assert 'Loading' in html

    def test_button_disabled_during_ops(self):
        html = read_html()
        assert 'disabled' in html, "Buttons should be disabled during operations"
        assert 'setDisabled' in html or '.disabled' in html or 'disabled = true' in html


# ──────────────────────────────────────────────────────────────────────────────
# Header
# ──────────────────────────────────────────────────────────────────────────────

class TestHeader:
    def test_header_exists(self):
        html = read_html()
        assert '<header' in html

    def test_header_has_title(self):
        html = read_html()
        assert 'OVDR' in html and 'Workplace' in html

    def test_host_info_element(self):
        html = read_html()
        assert 'host-info' in html or 'localhost' in html
