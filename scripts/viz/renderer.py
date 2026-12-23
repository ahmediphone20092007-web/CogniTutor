"""Render a self-contained, zero-CDN interactive HTML dashboard for CogniTutor."""

from __future__ import annotations

import base64
import html
import json
import os
import re
import secrets
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

_SAFE_DATA_IMAGE_RE = re.compile(
    r"^data:image/(?:png|jpeg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$",
    re.IGNORECASE,
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_REL_SPLIT_RE = re.compile(r"[/\\]")
_REPLACE_MAX_ATTEMPTS = 5
_REPLACE_BASE_DELAY_S = 0.05


def escape_html(text: str) -> str:
    """Strictly HTML-escape untrusted text for safe markup interpolation."""
    return html.escape(str(text), quote=True)


def _is_safe_relative_asset_key(key: str) -> bool:
    if not isinstance(key, str) or not key or _CONTROL_CHAR_RE.search(key):
        return False
    if key.startswith(("/", "\\")) or ":" in key:
        return False
    parts = _REL_SPLIT_RE.split(key)
    return bool(parts) and all(part not in ("", ".", "..") for part in parts)


def _sanitize_payload_for_html(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a non-mutating copy of payload with inline_assets filtered to safe local image URIs."""
    goals = payload.get("goals")
    if not isinstance(goals, list):
        return payload

    sanitized_goals: list[Any] = []
    changed = False
    for goal in goals:
        if not isinstance(goal, dict):
            sanitized_goals.append(goal)
            continue
        raw_assets = goal.get("inline_assets")
        if not isinstance(raw_assets, dict):
            sanitized_goals.append(goal)
            continue
        safe_assets = {
            key: value
            for key, value in raw_assets.items()
            if (
                isinstance(key, str)
                and isinstance(value, str)
                and _is_safe_relative_asset_key(key)
                and _SAFE_DATA_IMAGE_RE.match(value) is not None
            )
        }
        if len(safe_assets) != len(raw_assets):
            changed = True
            sanitized_goals.append({**goal, "inline_assets": safe_assets})
        else:
            sanitized_goals.append(goal)
    if not changed:
        return payload
    return {**payload, "goals": sanitized_goals}


def _replace_with_retry(src: Path, dst: Path) -> None:
    """Retry os.replace briefly on transient Windows PermissionError locks."""
    for attempt in range(_REPLACE_MAX_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= _REPLACE_MAX_ATTEMPTS:
                raise
            time.sleep(min(0.15, _REPLACE_BASE_DELAY_S * (attempt + 1)))


def serialize_json_for_html(payload: dict[str, Any]) -> str:
    """Serialize JSON safely for embedding inside a <script type="application/json"> tag."""
    raw = json.dumps(payload, ensure_ascii=False)
    # Escape characters that could break out of <script> or trigger JS line-separator bugs.
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _load_viz_asset(relative_path: str) -> str:
    """Read a bundled local frontend asset from scripts/viz/assets/ as UTF-8 text."""
    assets_root = (Path(__file__).resolve().parent / "assets").resolve()
    asset_path = (assets_root / relative_path).resolve()
    try:
        asset_path.relative_to(assets_root)
    except ValueError as exc:
        raise ValueError(f"Asset path escapes viz/assets directory: {relative_path!r}") from exc
    if not asset_path.is_file():
        raise FileNotFoundError(f"Required viz asset not found: {asset_path}")
    return asset_path.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _load_katex_css_inlined() -> str:
    """Load local KaTeX CSS with bundled .woff2 fonts inlined as data URIs."""
    css = _load_viz_asset("katex/katex.min.css")
    fonts_dir = (Path(__file__).resolve().parent / "assets" / "katex" / "fonts").resolve()

    def _replace_font_url(match: re.Match[str]) -> str:
        filename = match.group(1)
        font_file = (fonts_dir / filename).resolve()
        try:
            font_file.relative_to(fonts_dir)
        except ValueError:
            return match.group(0)
        if not font_file.is_file():
            return match.group(0)
        b64 = base64.b64encode(font_file.read_bytes()).decode("ascii")
        return f"url(data:font/woff2;base64,{b64})"

    return re.sub(r"url\(fonts/([^)]+\.woff2)\)", _replace_font_url, css)


@lru_cache(maxsize=1)
def _load_katex_js() -> str:
    """Load local KaTeX JS bundle (cached)."""
    return _load_viz_asset("katex/katex.min.js")


def _load_dashboard_js_bundle() -> str:
    """Concatenate ordered dashboard JS modules from assets/js/ inside one strict IIFE."""
    assets_root = (Path(__file__).resolve().parent / "assets").resolve()
    js_dir = (assets_root / "js").resolve()
    try:
        js_dir.relative_to(assets_root)
    except ValueError as exc:
        raise ValueError(f"Dashboard JS directory escapes viz/assets: {js_dir}") from exc
    if not js_dir.is_dir():
        raise FileNotFoundError(f"Required dashboard JS module directory not found: {js_dir}")
    module_files = sorted(path for path in js_dir.glob("*.js") if path.is_file())
    if not module_files:
        raise FileNotFoundError(f"No JS modules found in {js_dir}")
    body = "\n\n".join(path.read_text(encoding="utf-8") for path in module_files)
    return f'(function () {{\n  "use strict";\n\n{body}\n}})();\n'


def write_html_atomic(output_path: Path, html_content: str) -> None:
    """Atomically write UTF-8 HTML output to disk."""
    temp_path: Path | None = None
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(html_content)
        _replace_with_retry(temp_path, output_path)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Failed to save dashboard HTML to {output_path}: {exc}") from exc


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="ru" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; connect-src 'none'; font-src 'self' data:; img-src 'self' data: blob: file:; style-src 'unsafe-inline'; script-src 'nonce-__CSP_NONCE__';">
<title>CogniTutor</title>
<style>/*__KATEX_CSS__*/</style>
<style>/*__DASHBOARD_CSS__*/</style>
</head>
<body>
<div class="app-frame" id="app"></div>
<script id="cogni-data" type="application/json">__PAYLOAD_JSON__</script>
<script nonce="__CSP_NONCE__">/*__KATEX_JS__*/</script>
<script nonce="__CSP_NONCE__">/*__RICH_CONTENT_JS__*/</script>
<script nonce="__CSP_NONCE__">/*__COMMAND_PALETTE_JS__*/</script>
<script nonce="__CSP_NONCE__">/*__DASHBOARD_JS__*/</script>
</body>
</html>
"""


def render_dashboard_html(payload: dict[str, Any]) -> str:
    """Inject bundled offline CSS/JS assets (including KaTeX), CSP nonce, and escaped JSON payload."""
    nonce = secrets.token_urlsafe(16)
    safe_payload = _sanitize_payload_for_html(payload)
    rendered = (
        _HTML_TEMPLATE.replace("/*__KATEX_CSS__*/", _load_katex_css_inlined())
        .replace("/*__DASHBOARD_CSS__*/", _load_viz_asset("dashboard.css"))
        .replace("/*__KATEX_JS__*/", _load_katex_js())
        .replace("/*__RICH_CONTENT_JS__*/", _load_viz_asset("rich_content.js"))
        .replace("/*__COMMAND_PALETTE_JS__*/", _load_viz_asset("command_palette.js"))
        .replace("/*__DASHBOARD_JS__*/", _load_dashboard_js_bundle())
        .replace("__CSP_NONCE__", nonce)
    )
    return rendered.replace("__PAYLOAD_JSON__", serialize_json_for_html(safe_payload))
