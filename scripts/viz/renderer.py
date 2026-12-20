"""Render a self-contained, zero-CDN interactive HTML dashboard for CogniTutor."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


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
        os.replace(temp_path, output_path)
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
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none';">
<title>CogniTutor — Карта тем</title>
<style>
  :root,
  [data-theme="dark"] {
    color-scheme: dark;
    --bg-deep: #0f0f10;
    --bg: #141415;
    --surface: #19191b;
    --surface-raised: #232325;
    --border: rgba(237, 237, 237, 0.08);
    --border-strong: rgba(237, 237, 237, 0.16);
    --highlight-top: inset 0 1px 0 rgba(255, 255, 255, 0.08);
    --text: #ededed;
    --text-secondary: #a1a1a6;
    --text-muted: #85858b;
    --accent: #5b9cf6;
    --accent-soft: rgba(91, 156, 246, 0.14);
    --grid-dot: rgba(237, 237, 237, 0.06);
    --guide-line: rgba(237, 237, 237, 0.04);
    --edge: rgba(237, 237, 237, 0.14);
    --node-fill: #19191b;
    --node-fill-active: #232325;
    --node-border: rgba(237, 237, 237, 0.10);
    --st-mastered: #4cc38a;
    --st-mastered-soft: rgba(76, 195, 138, 0.14);
    --st-provisional: #5b9cf6;
    --st-provisional-soft: rgba(91, 156, 246, 0.14);
    --st-in_progress: #e5a84b;
    --st-in_progress-soft: rgba(229, 168, 75, 0.14);
    --st-available: #ededed;
    --st-available-soft: rgba(237, 237, 237, 0.10);
    --st-needs_review: #e5484d;
    --st-needs_review-soft: rgba(229, 72, 77, 0.14);
    --st-locked: #5a5a60;
    --st-locked-soft: rgba(90, 90, 96, 0.16);
    --btn-primary-bg: #ededed;
    --btn-primary-hover-bg: #dcdcdc;
    --btn-primary-fg: #141415;
    --toggle-track-bg: #232325;
    --toggle-track-border: rgba(237, 237, 237, 0.18);
    --toggle-track-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.25);
    --toggle-knob-bg: #a1a1a6;
    --gate-check-fg: #0f0f10;
    --flag-accent: #e5a84b;
    --flag-soft: rgba(229, 168, 75, 0.14);
    --flag-border: rgba(229, 168, 75, 0.38);
    --ease-spring: cubic-bezier(0.22, 1, 0.36, 1);
    --dur-hover: 160ms;
    --dur-press: 110ms;
    --edge-anc: #5b9bd5;
    --edge-desc: #3f9b78;
    --node-hover-border: rgba(255, 255, 255, 0.32);
    --node-selected-border: rgba(255, 255, 255, 0.32);
    --node-anc-border: rgba(91, 155, 213, 0.50);
    --node-desc-border: rgba(63, 155, 120, 0.48);
    --hover-subtle: rgba(255, 255, 255, 0.05);
    --scrollbar-thumb: rgba(255, 255, 255, 0.14);
    --scrollbar-thumb-hover: rgba(255, 255, 255, 0.26);
    --btn-active-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.28);
    --btn-active-glow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
  }
  [data-theme="light"] {
    color-scheme: light;
    --bg-deep: #f4f4f5;
    --bg: #fafafa;
    --surface: #ffffff;
    --surface-raised: #eef0f3;
    --border: rgba(23, 23, 23, 0.10);
    --border-strong: rgba(23, 23, 23, 0.20);
    --highlight-top: none;
    --text: #171717;
    --text-secondary: #525252;
    --text-muted: #66666d;
    --accent: #1d4ed8;
    --accent-soft: rgba(29, 78, 216, 0.10);
    --grid-dot: rgba(23, 23, 23, 0.10);
    --guide-line: rgba(23, 23, 23, 0.06);
    --edge: rgba(23, 23, 23, 0.22);
    --node-fill: #ffffff;
    --node-fill-active: #eef2ff;
    --node-border: rgba(23, 23, 23, 0.15);
    --st-mastered: #15803d;
    --st-mastered-soft: rgba(21, 128, 61, 0.10);
    --st-provisional: #1d4ed8;
    --st-provisional-soft: rgba(29, 78, 216, 0.10);
    --st-in_progress: #b45309;
    --st-in_progress-soft: rgba(180, 83, 9, 0.10);
    --st-available: #171717;
    --st-available-soft: rgba(23, 23, 23, 0.08);
    --st-needs_review: #dc2626;
    --st-needs_review-soft: rgba(220, 38, 38, 0.10);
    --st-locked: #8c8c94;
    --st-locked-soft: rgba(140, 140, 148, 0.14);
    --btn-primary-bg: #171717;
    --btn-primary-hover-bg: #2e2e30;
    --btn-primary-fg: #fafafa;
    --toggle-track-bg: #e4e4e7;
    --toggle-track-border: rgba(23, 23, 23, 0.22);
    --toggle-track-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.10);
    --toggle-knob-bg: #525252;
    --gate-check-fg: #ffffff;
    --flag-accent: #b45309;
    --flag-soft: rgba(180, 83, 9, 0.10);
    --flag-border: rgba(180, 83, 9, 0.36);
    --edge-anc: #3b78b5;
    --edge-desc: #2e8463;
    --node-hover-border: rgba(23, 23, 23, 0.34);
    --node-selected-border: rgba(29, 78, 216, 0.52);
    --node-anc-border: rgba(59, 120, 181, 0.55);
    --node-desc-border: rgba(46, 132, 99, 0.52);
    --hover-subtle: rgba(23, 23, 23, 0.055);
    --scrollbar-thumb: rgba(23, 23, 23, 0.24);
    --scrollbar-thumb-hover: rgba(23, 23, 23, 0.42);
    --btn-active-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.12);
    --btn-active-glow: inset 0 1px 0 rgba(255, 255, 255, 0.7);
  }
  * {
    box-sizing: border-box;
    scrollbar-width: thin;
    scrollbar-color: var(--scrollbar-thumb) transparent;
  }
  ::-webkit-scrollbar {
    width: 6px;
    height: 6px;
  }
  ::-webkit-scrollbar-track {
    background: transparent;
  }
  ::-webkit-scrollbar-thumb {
    background: var(--scrollbar-thumb);
    border-radius: 999px;
  }
  ::-webkit-scrollbar-thumb:hover {
    background: var(--scrollbar-thumb-hover);
  }
  ::-webkit-scrollbar-corner {
    background: transparent;
  }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, Arial, sans-serif;
    font-size: 14px;
    line-height: 1.45;
    background: var(--bg);
    color: var(--text);
    -webkit-font-smoothing: antialiased;
    user-select: none;
    -webkit-user-select: none;
  }
  .card-face-text,
  .plain-list,
  td,
  .inspector-id,
  .inspector-title,
  .header-why,
  .empty-state code,
  .warn-note,
  .trainer-feedback,
  input[type="text"] {
    user-select: text;
    -webkit-user-select: text;
  }
  .card-face-text,
  .plain-list,
  .inspector-id,
  .inspector-title,
  .header-why,
  .empty-state code,
  input[type="text"] {
    cursor: text;
  }
  .app-frame {
    min-height: 100vh;
  }
  .macos-titlebar {
    display: none;
  }
  html[data-desktop="true"] body {
    overflow: hidden;
  }
  html[data-desktop="true"] .app-frame {
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  html[data-desktop="true"][data-frameless="true"] .macos-titlebar {
    display: grid;
    grid-template-columns: 84px minmax(0, 1fr) 84px;
    align-items: center;
    height: 36px;
    flex-shrink: 0;
    background: var(--bg-deep);
    border-bottom: 1px solid var(--border);
    box-shadow: var(--highlight-top);
    user-select: none;
    -webkit-user-select: none;
  }
  .traffic-lights {
    display: flex;
    align-items: center;
    gap: 8px;
    padding-left: 14px;
    height: 100%;
  }
  .traffic-btn {
    width: 12px;
    height: 12px;
    padding: 0;
    border-radius: 50%;
    border: 0.5px solid rgba(0, 0, 0, 0.25);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    flex-shrink: 0;
    background-image: none;
    transition: transform var(--dur-press) var(--ease-spring),
                filter var(--dur-press) var(--ease-spring);
  }
  .traffic-btn.close {
    background: #ff5f57;
    color: #4d0000;
  }
  .traffic-btn.minimize {
    background: #febc2e;
    color: #5c3b00;
  }
  .traffic-btn.maximize {
    background: #28c840;
    color: #004d10;
  }
  .traffic-btn svg {
    width: 8px;
    height: 8px;
    opacity: 0;
    transform: scale(0.75);
    pointer-events: none;
    transition: opacity 150ms var(--ease-spring), transform 150ms var(--ease-spring);
  }
  .traffic-lights:hover .traffic-btn svg,
  .traffic-lights:focus-within .traffic-btn svg {
    opacity: 1;
    transform: scale(1);
  }
  .traffic-btn:active {
    transform: scale(0.9);
    filter: brightness(0.84);
  }
  .traffic-btn:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .titlebar-drag {
    grid-column: 2 / 4;
    padding-right: 84px;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    cursor: default;
  }
  .titlebar-logo {
    width: 14px;
    height: 14px;
    flex-shrink: 0;
    pointer-events: none;
  }
  .titlebar-title {
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.01em;
    color: var(--text-secondary);
    pointer-events: none;
  }
  .resize-handle {
    display: none;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-handle {
    display: block;
    position: fixed;
    z-index: 9999;
    background: transparent;
    user-select: none;
    -webkit-user-select: none;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-top {
    top: 0;
    left: 10px;
    right: 10px;
    height: 6px;
    cursor: ns-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-bottom {
    bottom: 0;
    left: 10px;
    right: 10px;
    height: 6px;
    cursor: ns-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-left {
    left: 0;
    top: 10px;
    bottom: 10px;
    width: 6px;
    cursor: ew-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-right {
    right: 0;
    top: 10px;
    bottom: 10px;
    width: 6px;
    cursor: ew-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-top-left {
    top: 0;
    left: 0;
    width: 10px;
    height: 10px;
    z-index: 10000;
    cursor: nwse-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-top-right {
    top: 0;
    right: 0;
    width: 10px;
    height: 10px;
    z-index: 10000;
    cursor: nesw-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-bottom-left {
    bottom: 0;
    left: 0;
    width: 10px;
    height: 10px;
    z-index: 10000;
    cursor: nesw-resize;
  }
  html[data-desktop="true"][data-frameless="true"] .resize-bottom-right {
    bottom: 0;
    right: 0;
    width: 10px;
    height: 10px;
    z-index: 10000;
    cursor: nwse-resize;
  }
  .mono {
    font-family: ui-monospace, "Cascadia Code", "JetBrains Mono", Consolas, monospace;
    font-variant-numeric: tabular-nums;
  }
  .shell {
    min-height: 100vh;
    display: grid;
    grid-template-columns: 264px minmax(0, 1fr);
  }
  html[data-desktop="true"] .shell {
    flex: 1;
    min-height: 0;
    overflow: hidden;
  }
  html[data-desktop="true"] .sidebar,
  html[data-desktop="true"] .main {
    height: 100%;
    overflow-y: auto;
  }
  @media (max-width: 960px) {
    .shell {
      grid-template-columns: 1fr;
    }
  }
  .sidebar {
    background: var(--bg-deep);
    border-right: 1px solid var(--border);
    padding: 24px 16px 20px;
    display: flex;
    flex-direction: column;
    gap: 24px;
  }
  @media (max-width: 960px) {
    .sidebar {
      border-right: none;
      border-bottom: 1px solid var(--border);
      gap: 16px;
    }
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 30px;
    padding: 4px 6px;
    overflow: visible;
    color: var(--text);
  }
  .brand svg {
    width: 18px;
    height: 18px;
    color: var(--text-secondary);
    flex-shrink: 0;
    overflow: visible;
  }
  .brand.compact {
    min-height: 24px;
    padding: 2px 6px;
    gap: 8px;
    color: var(--text-secondary);
  }
  .brand.compact svg {
    width: 15px;
    height: 15px;
  }
  .brand-name {
    font-size: 16px;
    font-weight: 500;
    line-height: 1.35;
    letter-spacing: -0.01em;
  }
  .brand-name.compact {
    font-size: 13px;
    font-weight: 500;
    color: var(--text-secondary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .nav-group {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .nav-label {
    font-size: 12px;
    font-weight: 400;
    color: var(--text-muted);
    padding: 0 8px 4px;
  }
  .nav-row {
    width: 100%;
    min-height: 36px;
    padding: 4px 8px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: var(--text-secondary);
    font: inherit;
    font-size: 13px;
    font-weight: 400;
    text-align: left;
    cursor: pointer;
    transition: background-color var(--dur-hover) var(--ease-spring),
                border-color var(--dur-hover) var(--ease-spring),
                color var(--dur-hover) var(--ease-spring),
                transform var(--dur-hover) var(--ease-spring),
                box-shadow var(--dur-hover) var(--ease-spring);
  }
  .nav-row.compact {
    min-height: 32px;
    justify-content: flex-start;
  }
  .nav-row:hover {
    background: var(--hover-subtle);
    color: var(--text);
  }
  .nav-row:active {
    transform: scale(0.985);
    transition-duration: var(--dur-press);
  }
  .nav-row.active {
    background: var(--surface-raised);
    border-color: var(--border-strong);
    box-shadow: var(--btn-active-glow);
    color: var(--text);
    font-weight: 500;
  }
  .nav-row-label {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
    flex: 1;
  }
  .nav-row-count {
    font-size: 12px;
    color: var(--text-muted);
    flex-shrink: 0;
  }
  .status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    flex-shrink: 0;
    display: inline-block;
  }
  .meta-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 0 8px;
  }
  .meta-row {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    font-size: 12px;
  }
  .meta-k {
    color: var(--text-muted);
    flex-shrink: 0;
  }
  .meta-v {
    color: var(--text-secondary);
    text-align: right;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sidebar-footer {
    margin-top: auto;
    padding-top: 16px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .footer-controls {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .footer-controls > button {
    flex: 1;
    justify-content: center;
    min-width: 0;
  }
  .lang-switch {
    display: inline-flex;
    align-items: center;
    padding: 2px;
    border-radius: 8px;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    flex-shrink: 0;
    height: 32px;
  }
  button.lang-btn:not(.traffic-btn):not(.nav-row) {
    height: 26px;
    padding: 0 8px;
    border: 1px solid transparent;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 500;
    color: var(--text-secondary);
    background: transparent;
  }
  button.lang-btn:not(.traffic-btn):not(.nav-row):hover:not(:disabled) {
    color: var(--text);
    background: var(--hover-subtle);
    border-color: transparent;
    box-shadow: none;
  }
  button.lang-btn:not(.traffic-btn):not(.nav-row).active {
    background: var(--surface);
    color: var(--text);
    border-color: var(--border-strong);
    box-shadow: none;
  }
  .demo-pill {
    margin-left: auto;
    padding: 2px 7px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 500;
    color: var(--flag-accent);
    background: var(--flag-soft);
    border: 1px solid var(--flag-border);
    flex-shrink: 0;
  }
  .snapshot-date {
    padding: 0 8px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .main {
    padding: 24px;
    display: flex;
    flex-direction: column;
    gap: 20px;
    max-width: 1560px;
    width: 100%;
    min-width: 0;
  }
  .header-row {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: 20px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--border);
  }
  .header-title-block {
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 240px;
    flex: 1;
  }
  .header-title {
    margin: 0;
    font-size: 24px;
    font-weight: 500;
    line-height: 1.2;
    letter-spacing: -0.02em;
  }
  .header-why {
    margin: 0;
    font-size: 14px;
    color: var(--text-secondary);
    max-width: 68ch;
  }
  .progress-wrap {
    display: flex;
    align-items: center;
    gap: 12px;
    max-width: 480px;
  }
  .progress-track {
    flex: 1;
    height: 6px;
    border-radius: 4px;
    background: var(--surface-raised);
    overflow: hidden;
    display: flex;
  }
  .progress-seg {
    height: 100%;
  }
  .progress-pct {
    font-size: 12px;
    color: var(--text-muted);
    min-width: 36px;
    text-align: right;
  }
  .header-right {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 14px;
  }
  @media (max-width: 960px) {
    .header-right {
      align-items: flex-start;
    }
  }
  .header-actions {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
  }
  .sync-status {
    font-size: 12px;
    color: var(--text-muted);
    white-space: nowrap;
  }
  .sync-status.error {
    color: var(--st-needs_review);
  }
  .refresh-icon {
    width: 14px;
    height: 14px;
    flex-shrink: 0;
  }
  button:disabled {
    opacity: 0.55;
    cursor: default;
  }
  button:disabled:hover {
    background: transparent;
    border-color: var(--border);
  }
  .metrics-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 24px;
  }
  .metric {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 84px;
  }
  .metric-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .metric-value {
    font-size: 28px;
    font-weight: 500;
    line-height: 1;
    color: var(--text);
  }
  .metric-value.accent {
    color: var(--accent);
  }
  .metric-value.warn {
    color: var(--st-needs_review);
  }
  .workspace-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(280px, 320px);
    gap: 16px;
    align-items: start;
  }
  .workspace-grid > * {
    min-width: 0;
  }
  @media (max-width: 1180px) {
    .workspace-grid {
      grid-template-columns: 1fr;
    }
  }
  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }
  .graph-toolbar {
    min-height: 48px;
    padding: 8px 16px;
    border-bottom: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .toolbar-group {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px;
  }
  button:not(.traffic-btn):not(.nav-row),
  input[type="text"] {
    font: inherit;
    font-size: 13px;
    color: var(--text);
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 8px;
    height: 32px;
    padding: 0 12px;
    transition: background-color var(--dur-hover) var(--ease-spring),
                border-color var(--dur-hover) var(--ease-spring),
                color var(--dur-hover) var(--ease-spring),
                transform var(--dur-hover) var(--ease-spring),
                box-shadow var(--dur-hover) var(--ease-spring),
                filter var(--dur-hover) var(--ease-spring);
  }
  input[type="text"] {
    background: var(--surface-raised);
    width: 176px;
  }
  input[type="text"]::placeholder {
    color: var(--text-muted);
  }
  button:not(.traffic-btn):not(.nav-row) {
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
  }
  button:not(.traffic-btn):not(.nav-row):hover:not(:disabled) {
    background: var(--hover-subtle);
    border-color: var(--border-strong);
    box-shadow: var(--highlight-top);
  }
  button:not(.traffic-btn):not(.nav-row):active:not(:disabled) {
    transform: scale(0.97);
    box-shadow: var(--btn-active-shadow);
    transition-duration: var(--dur-press);
  }
  button:not(.traffic-btn):not(.nav-row).active {
    background: var(--surface-raised);
    border-color: var(--border-strong);
    box-shadow: var(--btn-active-glow);
    color: var(--text);
    font-weight: 500;
  }
  button:not(.traffic-btn):not(.nav-row).primary {
    background: var(--btn-primary-bg);
    color: var(--btn-primary-fg);
    border-color: transparent;
    font-weight: 500;
  }
  button:not(.traffic-btn):not(.nav-row).primary:hover:not(:disabled) {
    background: var(--btn-primary-hover-bg);
    border-color: transparent;
    filter: none;
    box-shadow: none;
  }
  button.filter-btn {
    border-radius: 6px;
    height: 28px;
    padding: 0 8px;
    font-size: 12px;
    color: var(--text-secondary);
  }
  button.filter-btn.active {
    color: var(--text);
  }
  button.icon-btn {
    width: 32px;
    padding: 0;
    justify-content: center;
  }
  button:focus-visible,
  input:focus-visible,
  .nav-row:focus-visible,
  .chip:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .toggle-label {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 12px;
    color: var(--text-secondary);
    cursor: pointer;
    padding: 0 8px;
    height: 28px;
    border-radius: 6px;
    transition: color var(--dur-hover) var(--ease-spring);
  }
  .toggle-label:hover {
    color: var(--text);
  }
  .toggle-input {
    position: absolute;
    opacity: 0;
    width: 0;
    height: 0;
    pointer-events: none;
  }
  .toggle-switch {
    width: 28px;
    height: 16px;
    border-radius: 999px;
    background: var(--toggle-track-bg);
    border: 1px solid var(--toggle-track-border);
    position: relative;
    flex-shrink: 0;
    box-shadow: var(--toggle-track-shadow);
    transition: background-color var(--dur-hover) var(--ease-spring),
                border-color var(--dur-hover) var(--ease-spring),
                transform var(--dur-press) var(--ease-spring);
  }
  .toggle-knob {
    position: absolute;
    top: 2px;
    left: 2px;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--toggle-knob-bg);
    transition: transform var(--dur-hover) var(--ease-spring),
                background-color var(--dur-hover) var(--ease-spring);
  }
  .toggle-input:checked + .toggle-switch {
    background: var(--accent);
    border-color: var(--accent);
  }
  .toggle-input:checked + .toggle-switch .toggle-knob {
    transform: translateX(12px);
    background: #ffffff;
  }
  .toggle-label:active .toggle-switch {
    transform: scale(0.94);
  }
  .toggle-input:focus-visible + .toggle-switch {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .graph-viewport {
    position: relative;
    height: 540px;
    background: var(--bg-deep);
    overflow: hidden;
    user-select: none;
    cursor: grab;
  }
  .graph-viewport.dragging {
    cursor: grabbing;
  }
  .graph-viewport svg {
    width: 100%;
    height: 100%;
    display: block;
  }
  .graph-footer {
    min-height: 36px;
    padding: 8px 16px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .legend-group {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
  }
  .legend-item {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .legend-line {
    width: 14px;
    height: 2px;
    border-radius: 1px;
    display: inline-block;
  }
  .node-group {
    cursor: pointer;
    transition: opacity 200ms var(--ease-spring);
  }
  .node-group.dimmed {
    opacity: 0.25;
  }
  .node-card {
    transition: opacity 200ms var(--ease-spring);
  }
  .node-rect {
    transition: stroke 180ms var(--ease-spring),
                fill 180ms var(--ease-spring);
  }
  .node-group:hover .node-rect {
    stroke: var(--node-hover-border);
    fill: var(--node-fill-active);
  }
  .node-group.selected .node-rect {
    stroke: var(--node-selected-border);
    fill: var(--node-fill-active);
  }
  .node-group.anc .node-rect {
    stroke: var(--node-anc-border);
  }
  .node-group.desc .node-rect {
    stroke: var(--node-desc-border);
  }
  .edge-path {
    fill: none;
    stroke: var(--edge);
    stroke-width: 1.25;
    transition: opacity 200ms var(--ease-spring),
                stroke 200ms var(--ease-spring),
                stroke-width 200ms var(--ease-spring),
                stroke-opacity 200ms var(--ease-spring);
  }
  .edge-path.anc {
    stroke: var(--edge-anc);
    stroke-width: 1.5;
    stroke-opacity: 0.78;
  }
  .edge-path.desc {
    stroke: var(--edge-desc);
    stroke-width: 1.5;
    stroke-opacity: 0.78;
  }
  .edge-path.dimmed {
    opacity: 0.12;
  }
  @keyframes inspectorIn {
    0% {
      opacity: 0;
      transform: translateY(6px);
    }
    100% {
      opacity: 1;
      transform: translateY(0);
    }
  }
  @keyframes cardReveal {
    0% {
      opacity: 0;
      transform: translateY(8px) scale(0.99);
    }
    100% {
      opacity: 1;
      transform: translateY(0) scale(1);
    }
  }
  .inspector {
    box-sizing: border-box;
    width: 100%;
    min-width: 0;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    max-height: 624px;
    overflow-x: hidden;
    overflow-y: auto;
  }
  .inspector > * {
    min-width: 0;
    max-width: 100%;
  }
  .inspector.inspector-animate > * {
    animation: inspectorIn 180ms var(--ease-spring) both;
  }
  .card-reveal-body {
    display: flex;
    flex-direction: column;
    gap: 16px;
    animation: cardReveal 220ms var(--ease-spring) both;
  }
  .inspector-head-top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px;
    min-width: 0;
  }
  button.inspector-close:not(.traffic-btn):not(.nav-row) {
    width: 24px;
    height: 24px;
    padding: 0;
    border-color: transparent;
    border-radius: 6px;
    justify-content: center;
    color: var(--text-muted);
    flex-shrink: 0;
  }
  button.inspector-close:not(.traffic-btn):not(.nav-row):hover:not(:disabled) {
    color: var(--text);
    background: var(--hover-subtle);
    border-color: var(--border);
  }
  button.inspector-close svg {
    width: 10px;
    height: 10px;
    pointer-events: none;
  }
  .inspector-id {
    font-size: 12px;
    color: var(--text-muted);
    margin-bottom: 4px;
    min-width: 0;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .inspector-title {
    margin: 0;
    font-size: 16px;
    font-weight: 500;
    line-height: 1.35;
    min-width: 0;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .inspector-meta {
    margin-top: 8px;
    font-size: 12px;
    color: var(--text-secondary);
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    min-width: 0;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .stat-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    min-width: 0;
  }
  .stat-cell {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    min-width: 0;
    overflow: hidden;
    transition: border-color var(--dur-hover) var(--ease-spring);
  }
  .stat-k {
    font-size: 12px;
    color: var(--text-muted);
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .stat-v {
    font-size: 14px;
    font-weight: 500;
    margin-top: 2px;
    color: var(--text);
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .block-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-muted);
    margin-bottom: 8px;
  }
  .gate-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .gate-row {
    min-width: 0;
    min-height: 32px;
    padding: 6px 8px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--bg);
    display: flex;
    align-items: flex-start;
    gap: 8px;
    font-size: 13px;
    color: var(--text-secondary);
    transition: border-color var(--dur-hover) var(--ease-spring);
  }
  .gate-row > span:last-child {
    min-width: 0;
    flex: 1;
    overflow-wrap: anywhere;
    word-break: break-word;
    line-height: 1.35;
  }
  .gate-row.ok {
    border-color: var(--st-mastered);
    background: var(--st-mastered-soft);
    color: var(--text);
  }
  .gate-box {
    width: 16px;
    height: 16px;
    margin-top: 1px;
    border-radius: 4px;
    border: 1px solid var(--border-strong);
    display: grid;
    place-items: center;
    flex-shrink: 0;
    color: transparent;
  }
  .gate-row.ok .gate-box {
    border-color: var(--st-mastered);
    background: var(--st-mastered);
    color: var(--gate-check-fg);
  }
  .chip-list {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    min-width: 0;
    max-width: 100%;
  }
  button.chip:not(.traffic-btn):not(.nav-row),
  span.chip,
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: auto;
    min-height: 28px;
    padding: 4px 8px;
    border-radius: 6px;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    color: var(--text-secondary);
    font: inherit;
    font-size: 12px;
    line-height: 1.35;
    white-space: normal;
    cursor: pointer;
    min-width: 0;
    max-width: 100%;
    overflow-wrap: anywhere;
    word-break: break-word;
    text-align: left;
    transition: border-color var(--dur-hover) var(--ease-spring),
                background-color var(--dur-hover) var(--ease-spring),
                color var(--dur-hover) var(--ease-spring),
                transform var(--dur-press) var(--ease-spring);
  }
  button.chip:not(.traffic-btn):not(.nav-row):hover:not(:disabled),
  .chip:hover {
    background: var(--hover-subtle);
    border-color: var(--border-strong);
    color: var(--text);
    box-shadow: none;
  }
  button.chip:not(.traffic-btn):not(.nav-row):active:not(:disabled),
  .chip:active {
    transform: scale(0.97);
    box-shadow: var(--btn-active-shadow);
    transition-duration: var(--dur-press);
  }
  .plain-list {
    margin: 0;
    padding-left: 16px;
    font-size: 13px;
    color: var(--text-secondary);
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .plain-list li {
    min-width: 0;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .warn-note {
    background: var(--st-needs_review-soft);
    border: 1px solid rgba(229, 72, 77, 0.36);
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 13px;
    color: var(--st-needs_review);
  }
  .tabs-panel {
    padding: 16px 20px;
  }
  .tabs-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 1px solid var(--border);
  }
  .table-wrap {
    overflow-x: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }
  th, td {
    text-align: left;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }
  th {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-muted);
  }
  tbody tr:hover {
    background: var(--surface-raised);
  }
  tbody tr:last-child td {
    border-bottom: none;
  }
  .muted {
    color: var(--text-muted);
    font-size: 13px;
    margin: 0;
  }
  .empty-state {
    padding: 48px 24px;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
  }
  .empty-state h2 {
    margin: 0;
    font-size: 20px;
    font-weight: 500;
  }
  .empty-state code {
    padding: 8px 12px;
    border-radius: 8px;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    font-size: 13px;
    color: var(--text);
  }
  .empty-tip {
    margin: 0;
    font-size: 13px;
    color: var(--text-secondary);
  }
  .empty-tip code {
    padding: 3px 7px;
    font-size: 12px;
  }
  .empty-header {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .trainer-wrap {
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .trainer-topbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    font-size: 13px;
    color: var(--text-secondary);
  }
  .trainer-stats {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .trainer-card {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    transition: border-color var(--dur-hover) var(--ease-spring);
  }
  .trainer-card-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .trainer-card-meta-left {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .card-badge {
    display: inline-flex;
    align-items: center;
    padding: 2px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--surface-raised);
    color: var(--text-secondary);
    font-size: 12px;
  }
  .card-badge.due {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }
  .card-badge.flagged {
    border-color: var(--flag-border);
    background: var(--flag-soft);
    color: var(--flag-accent);
  }
  button.flag-btn:not(.traffic-btn):not(.nav-row) {
    border-color: var(--flag-border);
    color: var(--flag-accent);
    background: transparent;
  }
  button.flag-btn:not(.traffic-btn):not(.nav-row):hover:not(:disabled) {
    background: var(--flag-soft);
    border-color: var(--flag-accent);
    color: var(--flag-accent);
  }
  .flag-icon {
    width: 13px;
    height: 13px;
    flex-shrink: 0;
  }
  .card-face {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .card-face-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-muted);
  }
  .card-face-text {
    font-size: 16px;
    line-height: 1.5;
    color: var(--text);
    white-space: pre-wrap;
    word-break: break-word;
  }
  .card-divider {
    height: 1px;
    background: var(--border);
  }
  .trainer-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .rating-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 8px;
  }
  @media (max-width: 720px) {
    .rating-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
  button.rating-btn {
    height: 40px;
    justify-content: center;
    font-weight: 500;
    background: var(--surface);
  }
  button.rating-btn.again {
    border-color: rgba(229, 72, 77, 0.38);
    color: var(--st-needs_review);
  }
  button.rating-btn.again:hover:not(:disabled) {
    background: var(--st-needs_review-soft);
    border-color: var(--st-needs_review);
  }
  button.rating-btn.hard {
    border-color: rgba(229, 168, 75, 0.38);
    color: var(--st-in_progress);
  }
  button.rating-btn.hard:hover:not(:disabled) {
    background: var(--st-in_progress-soft);
    border-color: var(--st-in_progress);
  }
  button.rating-btn.good {
    border-color: rgba(76, 195, 138, 0.38);
    color: var(--st-mastered);
  }
  button.rating-btn.good:hover:not(:disabled) {
    background: var(--st-mastered-soft);
    border-color: var(--st-mastered);
  }
  button.rating-btn.easy {
    border-color: rgba(91, 156, 246, 0.38);
    color: var(--accent);
  }
  button.rating-btn.easy:hover:not(:disabled) {
    background: var(--accent-soft);
    border-color: var(--accent);
  }
  .trainer-feedback {
    padding: 8px 12px;
    border-radius: 8px;
    border: 1px solid var(--st-mastered);
    background: var(--st-mastered-soft);
    color: var(--text);
    font-size: 13px;
  }
  .trainer-feedback.flag {
    border-color: var(--flag-border);
    background: var(--flag-soft);
    color: var(--text);
  }
  .trainer-summary {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    transition: border-color var(--dur-hover) var(--ease-spring);
  }
  .trainer-summary h3 {
    margin: 0;
    font-size: 16px;
    font-weight: 500;
  }
  .cell-pre {
    white-space: pre-wrap;
    word-break: break-word;
    max-width: 360px;
  }
  .tab-note {
    margin: 0 0 12px;
    color: var(--text-muted);
    font-size: 13px;
  }
  .kbd-hint {
    font-size: 12px;
    color: var(--text-muted);
  }
</style>
</head>
<body>
<div class="app-frame" id="app"></div>
<script id="cogni-data" type="application/json">__PAYLOAD_JSON__</script>
<script>
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const STATUS_ORDER = ["mastered", "provisional", "in_progress", "available", "needs_review", "locked"];
  const GATE_KEYS = [
    "delayed_24h",
    "serial_3_or_bkt",
    "interleaved_transfer",
    "solo_depth",
    "cbm_c3",
    "format_ok"
  ];
  const RATING_CLASSES = { 1: "again", 2: "hard", 3: "good", 4: "easy" };
  const DAILY_CARD_LIMIT = 20;
  const POLL_INTERVAL_MS = 3000;
  const LANG_STORAGE_KEY = "cognitutor_lang";
  const THEME_STORAGE_KEY = "cognitutor_theme";

  const I18N = {
    ru: {
      pageTitle: "CogniTutor — Карта тем",
      windowControls: {
        close: "Закрыть",
        minimize: "Свернуть",
        maximize: "Развернуть / восстановить"
      },
      statuses: {
        mastered: "Освоено",
        provisional: "На проверке",
        in_progress: "В работе",
        available: "Доступно",
        needs_review: "Повторить",
        locked: "Закрыто"
      },
      levels: {
        novice: "Новичок",
        intermediate: "Средний",
        advanced: "Продвинутый"
      },
      weights: {
        high: "высокий",
        medium: "средний",
        low: "низкий"
      },
      highBadge: "важная",
      gates: {
        delayed_24h: "Повтор через 24 ч после сна",
        serial_3_or_bkt: "3 верных подряд или порог усвоения",
        interleaved_transfer: "Смешанный набор без названия темы",
        solo_depth: "Объяснён принцип и найдена ошибка",
        cbm_c3: "Уверенность 3 на верных ответах",
        format_ok: "Соблюдён формат и оформление цели"
      },
      errorTypes: {
        slip: "Описка (slip)",
        lapse: "Провал памяти (lapse)",
        rule: "Неверный метод (rule)",
        knowledge: "Пробел / заблуждение (knowledge)"
      },
      cardStates: {
        new: "Новая",
        learning: "Изучение",
        review: "Повтор",
        relearning: "Переучивание"
      },
      ratings: {
        1: "Снова",
        2: "Трудно",
        3: "Хорошо",
        4: "Легко"
      },
      sidebar: {
        workspace: "Рабочая область",
        demoBadge: "ДЕМО",
        goals: "Цели",
        emptyGoals: "Пока пусто",
        availableNow: "Доступно сейчас",
        noUnlocked: "Нет открытых тем",
        goalDetails: "Параметры цели",
        domain: "Домен",
        deadline: "Дедлайн",
        retention: "Удержание",
        cards: "Карточки",
        notSet: "не задан",
        daysShort: "дн.",
        overdue: "проср.",
        snapshot: "Снимок {date}",
        demoSnapshot: "Демо · {date}",
        lightTheme: "Светлая тема",
        darkTheme: "Тёмная тема",
        langLabel: "Язык интерфейса"
      },
      header: {
        why: "Зачем: {why}",
        mastered: "Освоено",
        dueToday: "На сегодня",
        openErrors: "Открытые ошибки",
        refresh: "Обновить",
        refreshTitle: "Обновить (R / F5)",
        syncErrorPrefix: "Ошибка: {error}",
        syncRefreshing: "Обновление…",
        syncAuto: "Авто · {time}",
        syncAuto3s: "Авто · 3с",
        syncDemo: "Демо-режим (в памяти)",
        syncSnapshot: "Снимок {date}",
        refreshFailed: "не удалось обновить"
      },
      graph: {
        all: "Все {count}",
        highWeight: "Высокий вес",
        searchPlaceholder: "Поиск темы",
        zoomOut: "Уменьшить",
        zoomIn: "Увеличить",
        fit: "Вписать",
        legendPrereq: "База (пререквизиты)",
        legendUnlocks: "Открывает дальше",
        footerHint: "Клик по узлу — детали и цепочка · Перетаскивание и колесо — навигация",
        emptyNodes: "В этой цели пока нет тем."
      },
      inspector: {
        title: "Детали темы",
        emptyHint: "Нажми на любой узел на карте или тему в списке слева, чтобы увидеть критерии мастерства, зависимости и источники.",
        clearSelectionTitle: "Сбросить выбор (Esc)",
        clearSelectionAria: "Сбросить выбор",
        tier: "Уровень {tier}",
        weight: "Вес: {weight}",
        wheelSpinning: "Сработало стоп-правило пробуксовки — смени объяснение или проверь базу ниже.",
        statBkt: "Усвоение (BKT)",
        statStreak: "Серия верных",
        statAttempts: "Попыток в окне",
        statBloom: "Цель (Bloom)",
        statLastStudied: "Посл. занятие",
        statNextReview: "След. повтор",
        masteryGate: "Шлюз мастерства ({done}/{total})",
        prereqs: "Пререквизиты ({count})",
        unlocks: "Открывает дальше ({count})",
        none: "Нет",
        sources: "Источники",
        srcUser: "[свой] {src}",
        srcAuto: "[авто] {src}",
        noSources: "Пока не привязаны (map-source или fetch-source).",
        benchmarks: "Эталонные задачи"
      },
      tabs: {
        due: "Очередь на сегодня ({count})",
        cards: "Карточки ({count})",
        errors: "Ошибки ({count})",
        constraints: "Требования ({count})"
      },
      dueTab: {
        empty: "На сегодня повторений нет — можно брать следующую доступную тему.",
        colType: "Тип",
        colNode: "Узел",
        colDetails: "Детали",
        colDue: "Срок",
        rowMisconception: "Заблуждение (C={cbm})",
        rowNode: "Узел ({status})",
        rowCard: "Карточка ({type})"
      },
      errorsTab: {
        empty: "Журнал ошибок пока пуст.",
        colDate: "Дата",
        colNode: "Узел",
        colType: "Тип",
        colCbm: "CBM",
        colWhat: "Что произошло",
        colStatus: "Статус",
        resolved: "Закрыто",
        reviewPrefix: "Повтор {date}",
        open: "Открыто"
      },
      constraintsTab: {
        empty: "Отдельных требований к формату не задано."
      },
      cardsTab: {
        staticNote: "Режим статического снимка (только чтение). Для интерактивного повторения карточек запусти scripts/dashboard.py.",
        emptyCards: "Карточек для этой цели пока нет.",
        colNode: "Узел",
        colType: "Тип",
        colFront: "Вопрос",
        colBack: "Ответ",
        colState: "Состояние",
        colDue: "Срок",
        flaggedBadge: "Флаг ИИ",
        session: "Сессия: {done} / {target}",
        dueNow: "К повторению сейчас: {count}",
        dailyCapSuffix: " (дневной лимит {cap})",
        allDoneTitle: "Все карточки на сегодня повторены",
        noneDueTitle: "На сегодня карточек к повторению нет",
        capReachedTitle: "Дневной лимит ({cap}) выполнен",
        capReachedBody: "Осталось к повторению: {left}. Можно остановиться или продолжить ещё на {step}.",
        continueBtn: "Продолжить (+{step})",
        aiReviewList: "Для разбора с ИИ (1/f): {ids}",
        allGoalCards: "Все карточки цели ({count})",
        reps: "reps: {count}",
        lapses: "lapses: {count}",
        duePrefix: "срок: {date}",
        front: "Вопрос",
        back: "Ответ",
        showAnswer: "Показать ответ",
        revealHint: "Пробел / Enter · F — флаг для ИИ",
        flagForTutor: "Разобрать с ИИ",
        flaggedDone: "Помечена для разбора с ИИ",
        flagHint: "Клавиша F — пометить без изменения FSRS",
        demoHint: "Демо-режим: оценки и флаги сохраняются только в памяти на время сессии",
        keysHint: "Клавиши 1–4 — оценка · F — флаг для ИИ · запись за 0 токенов",
        feedbackSaved: "{label} → {due} (+{days} дн.)",
        feedbackSavedFallback: "Оценка сохранена",
        feedbackFlagged: "Карточка {id} помечена для разбора с ИИ (FSRS не изменён).",
        feedbackReviewError: "Не удалось сохранить оценку карточки.",
        feedbackFlagError: "Не удалось пометить карточку."
      },
      emptyState: {
        title: "Учебных целей пока нет",
        body: "Откройте проект в ИИ-агенте и напишите свою цель, например:",
        promptExample: "Привет, хочу поставить новую учебную цель: <что хочешь выучить>",
        demoTip: "Посмотреть интерфейс сразу без настройки: ",
        demoCmd: "python scripts/dashboard.py --demo",
        profileMissingNote: "Файл state/profile.json ещё не создан — это нормально для первого запуска."
      }
    },
    en: {
      pageTitle: "CogniTutor — Topic Map",
      windowControls: {
        close: "Close",
        minimize: "Minimize",
        maximize: "Maximize / Restore"
      },
      statuses: {
        mastered: "Mastered",
        provisional: "Provisional",
        in_progress: "In progress",
        available: "Available",
        needs_review: "Needs review",
        locked: "Locked"
      },
      levels: {
        novice: "Novice",
        intermediate: "Intermediate",
        advanced: "Advanced"
      },
      weights: {
        high: "high",
        medium: "medium",
        low: "low"
      },
      highBadge: "high",
      gates: {
        delayed_24h: "Delayed check 24h after sleep",
        serial_3_or_bkt: "3 correct in a row or mastery threshold",
        interleaved_transfer: "Interleaved set without topic label",
        solo_depth: "Explained principle and spotted an error",
        cbm_c3: "Confidence 3 on correct answers",
        format_ok: "Follows goal format requirements"
      },
      errorTypes: {
        slip: "Slip",
        lapse: "Memory lapse",
        rule: "Wrong method (rule)",
        knowledge: "Gap / misconception"
      },
      cardStates: {
        new: "New",
        learning: "Learning",
        review: "Review",
        relearning: "Relearning"
      },
      ratings: {
        1: "Again",
        2: "Hard",
        3: "Good",
        4: "Easy"
      },
      sidebar: {
        workspace: "Workspace",
        demoBadge: "DEMO",
        goals: "Goals",
        emptyGoals: "No goals yet",
        availableNow: "Available now",
        noUnlocked: "No unlocked topics",
        goalDetails: "Goal settings",
        domain: "Domain",
        deadline: "Deadline",
        retention: "Retention",
        cards: "Cards",
        notSet: "not set",
        daysShort: "d",
        overdue: "overdue",
        snapshot: "Snapshot {date}",
        demoSnapshot: "Demo · {date}",
        lightTheme: "Light theme",
        darkTheme: "Dark theme",
        langLabel: "Interface language"
      },
      header: {
        why: "Why: {why}",
        mastered: "Mastered",
        dueToday: "Due today",
        openErrors: "Open errors",
        refresh: "Refresh",
        refreshTitle: "Refresh (R / F5)",
        syncErrorPrefix: "Error: {error}",
        syncRefreshing: "Refreshing…",
        syncAuto: "Auto · {time}",
        syncAuto3s: "Auto · 3s",
        syncDemo: "Demo mode (in-memory)",
        syncSnapshot: "Snapshot {date}",
        refreshFailed: "refresh failed"
      },
      graph: {
        all: "All {count}",
        highWeight: "High weight",
        searchPlaceholder: "Search topic",
        zoomOut: "Zoom out",
        zoomIn: "Zoom in",
        fit: "Fit",
        legendPrereq: "Prerequisites",
        legendUnlocks: "Unlocks next",
        footerHint: "Click node — details and chain · Drag & wheel — navigate",
        emptyNodes: "This goal has no topics yet."
      },
      inspector: {
        title: "Topic details",
        emptyHint: "Click any node on the map or a topic in the sidebar to view mastery criteria, dependencies, and sources.",
        clearSelectionTitle: "Clear selection (Esc)",
        clearSelectionAria: "Clear selection",
        tier: "Tier {tier}",
        weight: "Weight: {weight}",
        wheelSpinning: "Wheel-spinning guard triggered — change explanation or check prerequisites below.",
        statBkt: "Mastery (BKT)",
        statStreak: "Correct streak",
        statAttempts: "Attempts in window",
        statBloom: "Target (Bloom)",
        statLastStudied: "Last studied",
        statNextReview: "Next review",
        masteryGate: "Mastery gate ({done}/{total})",
        prereqs: "Prerequisites ({count})",
        unlocks: "Unlocks next ({count})",
        none: "None",
        sources: "Sources",
        srcUser: "[user] {src}",
        srcAuto: "[auto] {src}",
        noSources: "Not linked yet (map-source or fetch-source).",
        benchmarks: "Benchmark tasks"
      },
      tabs: {
        due: "Due queue ({count})",
        cards: "Cards ({count})",
        errors: "Errors ({count})",
        constraints: "Requirements ({count})"
      },
      dueTab: {
        empty: "Nothing due today — you can pick the next available topic.",
        colType: "Type",
        colNode: "Node",
        colDetails: "Details",
        colDue: "Due",
        rowMisconception: "Misconception (C={cbm})",
        rowNode: "Topic ({status})",
        rowCard: "Card ({type})"
      },
      errorsTab: {
        empty: "The error log is empty.",
        colDate: "Date",
        colNode: "Node",
        colType: "Type",
        colCbm: "CBM",
        colWhat: "What happened",
        colStatus: "Status",
        resolved: "Resolved",
        reviewPrefix: "Due {date}",
        open: "Open"
      },
      constraintsTab: {
        empty: "No extra format requirements defined."
      },
      cardsTab: {
        staticNote: "Static snapshot (read-only). Run scripts/dashboard.py for interactive card reviews.",
        emptyCards: "No cards for this goal yet.",
        colNode: "Node",
        colType: "Type",
        colFront: "Front",
        colBack: "Back",
        colState: "State",
        colDue: "Due",
        flaggedBadge: "Flagged",
        session: "Session: {done} / {target}",
        dueNow: "Due now: {count}",
        dailyCapSuffix: " (daily cap {cap})",
        allDoneTitle: "All due cards for today are done",
        noneDueTitle: "No cards due today",
        capReachedTitle: "Daily cap ({cap}) reached",
        capReachedBody: "Remaining due: {left}. Stop here or continue with {step} more.",
        continueBtn: "Continue (+{step})",
        aiReviewList: "Flagged for AI tutor (1/f): {ids}",
        allGoalCards: "All goal cards ({count})",
        reps: "reps: {count}",
        lapses: "lapses: {count}",
        duePrefix: "due: {date}",
        front: "Question",
        back: "Answer",
        showAnswer: "Show answer",
        revealHint: "Space / Enter · F — flag for tutor",
        flagForTutor: "Flag for tutor",
        flaggedDone: "Flagged for tutor",
        flagHint: "Press F to flag without changing FSRS",
        demoHint: "Demo mode: ratings and flags stay in memory for this session only",
        keysHint: "Keys 1–4 — rate · F — flag for tutor · 0-token local update",
        feedbackSaved: "{label} → {due} (+{days} d)",
        feedbackSavedFallback: "Rating saved",
        feedbackFlagged: "Card {id} flagged for tutor review (FSRS unchanged).",
        feedbackReviewError: "Could not save card rating.",
        feedbackFlagError: "Could not flag card."
      },
      emptyState: {
        title: "No learning goals yet",
        body: "Open this project in your AI agent and describe your goal, for example:",
        promptExample: "Hi, I want to start a new learning goal: <what you want to learn>",
        demoTip: "Preview the interface right now without setup: ",
        demoCmd: "python scripts/dashboard.py --demo",
        profileMissingNote: "state/profile.json does not exist yet — this is expected on first launch."
      }
    }
  };

  let payload = JSON.parse(document.getElementById("cogni-data").textContent);
  let lastStateStamp = payload.state_stamp || null;
  let isRefreshing = false;
  let cardBusy = false;
  let lastSyncLabel = "";
  let syncError = "";
  let pollTimerId = null;

  function safeStorageGet(key) {
    try {
      return window.localStorage ? window.localStorage.getItem(key) : null;
    } catch (_err) {
      return null;
    }
  }

  function safeStorageSet(key, value) {
    try {
      if (window.localStorage) {
        window.localStorage.setItem(key, value);
      }
    } catch (_err) {
      // Ignore storage errors in restricted webviews or private browsing.
    }
  }

  function payloadHasCyrillic(data) {
    const cyrillicRe = /[А-Яа-яЁё]/;
    const goals = data && Array.isArray(data.goals) ? data.goals : [];
    for (let i = 0; i < goals.length; i += 1) {
      const g = goals[i];
      if (!g || typeof g !== "object") continue;
      if (cyrillicRe.test(String(g.title || "")) || cyrillicRe.test(String(g.why || ""))) {
        return true;
      }
      const constraints = Array.isArray(g.format_constraints) ? g.format_constraints : [];
      for (let j = 0; j < constraints.length; j += 1) {
        if (cyrillicRe.test(String(constraints[j] || ""))) return true;
      }
      const nodes = Array.isArray(g.nodes) ? g.nodes : [];
      for (let j = 0; j < nodes.length; j += 1) {
        if (nodes[j] && cyrillicRe.test(String(nodes[j].title || ""))) return true;
      }
      const errors = Array.isArray(g.errors) ? g.errors : [];
      for (let j = 0; j < errors.length; j += 1) {
        if (errors[j] && cyrillicRe.test(String(errors[j].what_happened || ""))) return true;
      }
      const cards = Array.isArray(g.cards) ? g.cards : [];
      for (let j = 0; j < cards.length; j += 1) {
        if (cards[j] && (cyrillicRe.test(String(cards[j].front || "")) || cyrillicRe.test(String(cards[j].back || "")))) {
          return true;
        }
      }
    }
    return false;
  }

  function isRussianSystemLocale() {
    const nav = window.navigator;
    if (!nav) return false;
    const list = Array.isArray(nav.languages) && nav.languages.length
      ? nav.languages
      : (nav.language ? [nav.language] : []);
    return list.some(function (loc) { return /^ru\b/i.test(String(loc || "")); });
  }

  function detectInitialLang() {
    const saved = safeStorageGet(LANG_STORAGE_KEY);
    if (saved === "ru" || saved === "en") return saved;
    if (payloadHasCyrillic(payload) || isRussianSystemLocale()) return "ru";
    return "en";
  }

  function detectInitialTheme() {
    const saved = safeStorageGet(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
    return "dark";
  }

  const state = {
    goalId: payload.selected_goal,
    selectedNodeId: null,
    statusFilter: "all",
    highWeightOnly: false,
    search: "",
    activeTab: "due",
    theme: detectInitialTheme(),
    lang: detectInitialLang(),
    panX: 0,
    panY: 0,
    zoom: 1,
    hasManualView: false,
    cardSessions: {}
  };

  function getDict() {
    return Object.prototype.hasOwnProperty.call(I18N, state.lang) ? I18N[state.lang] : I18N.en;
  }

  function t(path, vars) {
    const parts = path.split(".");
    let cur = getDict();
    for (let i = 0; i < parts.length; i += 1) {
      if (cur && typeof cur === "object" && Object.prototype.hasOwnProperty.call(cur, parts[i])) {
        cur = cur[parts[i]];
      } else {
        cur = undefined;
        break;
      }
    }
    if (typeof cur !== "string") {
      let fb = I18N.en;
      for (let i = 0; i < parts.length; i += 1) {
        if (fb && typeof fb === "object" && Object.prototype.hasOwnProperty.call(fb, parts[i])) {
          fb = fb[parts[i]];
        } else {
          return path;
        }
      }
      cur = typeof fb === "string" ? fb : path;
    }
    if (!vars) return cur;
    return cur.replace(/\{([A-Za-z0-9_]+)\}/g, function (_m, key) {
      return Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : "";
    });
  }

  function statusLabel(status) {
    return ownGet(getDict().statuses, status, status);
  }

  function levelLabel(level) {
    return ownGet(getDict().levels, level, level);
  }

  function weightLabel(weight) {
    return ownGet(getDict().weights, weight, weight);
  }

  function errorTypeLabel(errType) {
    return ownGet(getDict().errorTypes, errType, errType || "—");
  }

  function cardStateLabel(cardState) {
    return ownGet(getDict().cardStates, cardState, cardState || "new");
  }

  function ratingLabel(value) {
    return ownGet(getDict().ratings, String(value), String(value));
  }

  function setLang(nextLang) {
    if (nextLang !== "ru" && nextLang !== "en") return;
    state.lang = nextLang;
    safeStorageSet(LANG_STORAGE_KEY, nextLang);
    syncDocumentPrefs();
    renderPreservingFocus();
  }

  function setTheme(nextTheme) {
    if (nextTheme !== "light" && nextTheme !== "dark") return;
    state.theme = nextTheme;
    safeStorageSet(THEME_STORAGE_KEY, nextTheme);
    syncDocumentPrefs();
    renderPreservingFocus();
  }

  function syncDocumentPrefs() {
    document.documentElement.setAttribute("data-theme", state.theme);
    document.documentElement.setAttribute("lang", state.lang);
    document.title = t("pageTitle");
  }

  function getDesktopApi() {
    if (window.pywebview && window.pywebview.api) {
      return window.pywebview.api;
    }
    return null;
  }

  function isDesktopRuntime() {
    return Boolean(getDesktopApi() || payload.desktop_mode);
  }

  function isFramelessRuntime() {
    return Boolean(isDesktopRuntime() && payload.frameless);
  }

  function syncDesktopRootAttr() {
    if (isDesktopRuntime()) {
      document.documentElement.setAttribute("data-desktop", "true");
    } else {
      document.documentElement.removeAttribute("data-desktop");
    }
    if (isFramelessRuntime()) {
      document.documentElement.setAttribute("data-frameless", "true");
    } else {
      document.documentElement.removeAttribute("data-frameless");
    }
  }

  function makeTitlebarLogo() {
    const svg = svgEl("svg", { class: "titlebar-logo", viewBox: "0 0 16 16", fill: "none" });
    svg.appendChild(svgEl("path", { d: "M4.1 8 C 7.2 8, 7.6 4.4, 11.4 4.4", stroke: "var(--text-muted)", "stroke-width": 1.35, "stroke-linecap": "round" }));
    svg.appendChild(svgEl("path", { d: "M4.1 8 C 7.2 8, 7.6 11.6, 11.4 11.6", stroke: "var(--text-muted)", "stroke-width": 1.35, "stroke-linecap": "round" }));
    svg.appendChild(svgEl("circle", { cx: 3.6, cy: 8, r: 1.9, fill: "var(--text)" }));
    svg.appendChild(svgEl("circle", { cx: 11.9, cy: 4.4, r: 1.9, fill: "var(--edge-anc)" }));
    svg.appendChild(svgEl("circle", { cx: 11.9, cy: 11.6, r: 1.9, fill: "var(--edge-desc)" }));
    return svg;
  }

  function makeTrafficIcon(kind) {
    const svg = svgEl("svg", { viewBox: "0 0 8 8", fill: "none", stroke: "currentColor", "stroke-width": 1.35, "stroke-linecap": "round" });
    if (kind === "close") {
      svg.appendChild(svgEl("path", { d: "M1.7 1.7L6.3 6.3M6.3 1.7L1.7 6.3" }));
    } else if (kind === "minimize") {
      svg.appendChild(svgEl("path", { d: "M1.4 4H6.6" }));
    } else {
      svg.appendChild(svgEl("path", { d: "M4 1.4V6.6M1.4 4H6.6" }));
    }
    return svg;
  }

  function makeFlagIcon() {
    const svg = svgEl("svg", { class: "flag-icon", viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", "stroke-width": 1.5, "stroke-linejoin": "round", "stroke-linecap": "round" });
    svg.appendChild(svgEl("path", { d: "M3.5 14V2.5M3.5 3h8l-1.8 3 1.8 3h-8" }));
    return svg;
  }

  function callWindowAction(methodName, arg) {
    const api = getDesktopApi();
    if (!api || typeof api[methodName] !== "function") return;
    try {
      const maybePromise = arg === undefined ? api[methodName]() : api[methodName](arg);
      if (maybePromise && typeof maybePromise.catch === "function") {
        maybePromise.catch(function () {});
      }
    } catch (_err) {
      // Ignore bridge errors during shutdown.
    }
  }

  function buildResizeHandles() {
    const frag = document.createDocumentFragment();
    const edges = ["top", "bottom", "left", "right", "top-left", "top-right", "bottom-left", "bottom-right"];
    edges.forEach(function (edge) {
      const handle = el("div", {
        className: "resize-handle resize-" + edge,
        "data-resize-edge": edge,
        onMousedown: function (ev) {
          if (ev.button !== 0) return;
          ev.preventDefault();
          ev.stopPropagation();
          callWindowAction("window_start_resize", edge);
        }
      });
      frag.appendChild(handle);
    });
    return frag;
  }

  function buildTitlebar() {
    const bar = el("div", { className: "macos-titlebar" });
    const lights = el("div", { className: "traffic-lights" });

    const controls = [
      { cls: "close", kind: "close", title: t("windowControls.close"), method: "window_close" },
      { cls: "minimize", kind: "minimize", title: t("windowControls.minimize"), method: "window_minimize" },
      { cls: "maximize", kind: "maximize", title: t("windowControls.maximize"), method: "window_toggle_maximize" }
    ];
    controls.forEach(function (ctrl) {
      const btn = el("button", {
        type: "button",
        className: "traffic-btn " + ctrl.cls,
        title: ctrl.title,
        "aria-label": ctrl.title,
        onClick: function (ev) {
          ev.stopPropagation();
          callWindowAction(ctrl.method);
        }
      });
      btn.appendChild(makeTrafficIcon(ctrl.kind));
      lights.appendChild(btn);
    });

    const drag = el("div", {
      className: "titlebar-drag",
      onMousedown: function (ev) {
        if (ev.button !== 0) return;
        if (ev.detail >= 2) return;
        if (ev.target && ev.target.closest && ev.target.closest("button, a, input, select, textarea, .traffic-lights")) {
          return;
        }
        ev.preventDefault();
        callWindowAction("window_start_drag");
      },
      onDblclick: function (ev) {
        if (ev.target && ev.target.closest && ev.target.closest("button, .traffic-lights")) {
          return;
        }
        callWindowAction("window_toggle_maximize");
      }
    });
    drag.appendChild(makeTitlebarLogo());
    drag.appendChild(el("span", { className: "titlebar-title" }, "CogniTutor"));

    bar.appendChild(lights);
    bar.appendChild(drag);
    return bar;
  }

  function formatClockNow() {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    const ss = String(now.getSeconds()).padStart(2, "0");
    return hh + ":" + mm + ":" + ss;
  }

  function getSessionDueCards(goal, session) {
    const dueCards = (goal && goal.due && Array.isArray(goal.due.cards)) ? goal.due.cards : [];
    const deferred = session && Array.isArray(session.deferredIds) ? session.deferredIds : [];
    if (!deferred.length) return dueCards;
    return dueCards.filter(function (c) { return deferred.indexOf(c.id) === -1; });
  }

  function ensureCardSession(goal) {
    if (!goal) return null;
    if (!Object.prototype.hasOwnProperty.call(state.cardSessions, goal.goal_id)) {
      state.cardSessions[goal.goal_id] = {
        reviewed: 0,
        cap: DAILY_CARD_LIMIT,
        counts: { 1: 0, 2: 0, 3: 0, 4: 0 },
        againIds: [],
        flaggedIds: [],
        deferredIds: [],
        currentCardId: null,
        revealed: false,
        lastFeedback: null,
        error: ""
      };
    }
    const session = state.cardSessions[goal.goal_id];
    const queue = getSessionDueCards(goal, session);
    const stillQueued = session.currentCardId && queue.some(function (c) { return c.id === session.currentCardId; });
    if (!stillQueued) {
      session.currentCardId = queue.length ? queue[0].id : null;
      session.revealed = false;
    }
    return session;
  }

  function getCurrentSessionCard(goal) {
    const session = ensureCardSession(goal);
    if (!session) return null;
    const queue = getSessionDueCards(goal, session);
    if (!queue.length || session.reviewed >= session.cap) return null;
    return queue.find(function (c) { return c.id === session.currentCardId; }) || queue[0];
  }

  function collectAiReviewIds(goal, session) {
    const ids = [];
    function pushUnique(id) {
      if (id && ids.indexOf(id) === -1) ids.push(id);
    }
    if (session) {
      session.againIds.forEach(pushUnique);
      session.flaggedIds.forEach(pushUnique);
    }
    const allCards = goal && Array.isArray(goal.cards) ? goal.cards : [];
    allCards.forEach(function (c) {
      if (c && c.flagged_for_review) pushUnique(c.id);
    });
    return ids;
  }

  function formatFeedbackText(fb) {
    if (!fb) return "";
    if (fb.kind === "review") {
      return t("cardsTab.feedbackSaved", {
        label: ratingLabel(fb.rating),
        due: fb.due,
        days: fb.days
      });
    }
    if (fb.kind === "review_fallback") {
      return t("cardsTab.feedbackSavedFallback");
    }
    if (fb.kind === "flagged") {
      return t("cardsTab.feedbackFlagged", { id: fb.cardId });
    }
    return "";
  }

  function applyLivePayload(nextPayload) {
    if (!nextPayload || typeof nextPayload !== "object") return;
    payload = nextPayload;
    lastStateStamp = payload.state_stamp || lastStateStamp;
    lastSyncLabel = formatClockNow();
    syncError = "";

    const goals = Array.isArray(payload.goals) ? payload.goals : [];
    const keepGoal = goals.find(function (g) { return g.goal_id === state.goalId; });
    state.goalId = keepGoal ? keepGoal.goal_id : (payload.selected_goal || (goals.length ? goals[0].goal_id : null));
    const activeGoal = getActiveGoal();
    if (!activeGoal || !activeGoal.nodes.some(function (n) { return n.id === state.selectedNodeId; })) {
      state.selectedNodeId = null;
    }
    if (activeGoal) {
      ensureCardSession(activeGoal);
    }
  }

  function getSyncStatusText() {
    if (syncError) {
      return t("header.syncErrorPrefix", { error: syncError });
    }
    if (payload.demo_mode) {
      return t("header.syncDemo");
    }
    if (getDesktopApi()) {
      if (isRefreshing) return t("header.syncRefreshing");
      return lastSyncLabel
        ? t("header.syncAuto", { time: lastSyncLabel })
        : t("header.syncAuto3s");
    }
    return t("header.syncSnapshot", { date: payload.generated_at });
  }

  function updateSyncStatusDom() {
    const btn = document.getElementById("refresh-btn");
    if (btn) {
      btn.disabled = isRefreshing;
    }
    const statusNode = document.getElementById("sync-status");
    if (!statusNode) return;
    statusNode.className = syncError ? "sync-status mono error" : "sync-status mono";
    statusNode.textContent = getSyncStatusText();
  }

  function captureSearchFocus() {
    const active = document.activeElement;
    if (active && active.id === "topic-search") {
      return {
        focused: true,
        start: typeof active.selectionStart === "number" ? active.selectionStart : null,
        end: typeof active.selectionEnd === "number" ? active.selectionEnd : null
      };
    }
    return { focused: false, start: null, end: null };
  }

  function restoreSearchFocus(snapshot) {
    if (!snapshot || !snapshot.focused) return;
    const input = document.getElementById("topic-search");
    if (!input) return;
    input.focus();
    if (snapshot.start !== null && snapshot.end !== null) {
      try {
        input.setSelectionRange(snapshot.start, snapshot.end);
      } catch (_err) {
        // Ignore selection errors on unsupported input states.
      }
    }
  }

  function renderPreservingFocus() {
    const focusSnap = captureSearchFocus();
    render();
    restoreSearchFocus(focusSnap);
  }

  async function triggerRefresh(opts) {
    const manual = Boolean(opts && opts.manual);
    const api = getDesktopApi();
    if (!api) {
      if (manual) {
        window.location.reload();
      }
      return;
    }
    if (isRefreshing) return;
    isRefreshing = true;
    updateSyncStatusDom();
    try {
      const nextPayload = await api.get_payload(state.goalId);
      applyLivePayload(nextPayload);
      renderPreservingFocus();
    } catch (err) {
      syncError = err && err.message ? String(err.message) : t("header.refreshFailed");
      updateSyncStatusDom();
    } finally {
      isRefreshing = false;
      updateSyncStatusDom();
    }
  }

  async function pollStateStamp() {
    const api = getDesktopApi();
    if (!api || payload.demo_mode || isRefreshing || cardBusy || document.visibilityState === "hidden") return;
    try {
      const res = await api.get_state_stamp();
      if (res && typeof res.stamp === "string" && res.stamp !== lastStateStamp) {
        await triggerRefresh({ manual: false });
      }
    } catch (_err) {
      // Next polling tick will retry transparently.
    }
  }

  function startAutoPolling() {
    if (pollTimerId !== null || payload.demo_mode) return;
    pollTimerId = window.setInterval(pollStateStamp, POLL_INTERVAL_MS);
  }

  function isEditableTarget(target) {
    if (!target || typeof target !== "object") return false;
    const tag = String(target.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target.isContentEditable);
  }

  function revealCurrentCard() {
    const goal = getActiveGoal();
    if (!goal || !getDesktopApi()) return;
    const session = ensureCardSession(goal);
    const card = getCurrentSessionCard(goal);
    if (!card || !session || session.revealed) return;
    session.revealed = true;
    session.error = "";
    renderPreservingFocus();
  }

  async function submitCardReview(ratingValue) {
    const api = getDesktopApi();
    const goal = getActiveGoal();
    if (!api || !goal || cardBusy) return;
    const session = ensureCardSession(goal);
    const card = getCurrentSessionCard(goal);
    if (!card || !session || !session.revealed) return;

    cardBusy = true;
    session.error = "";
    renderPreservingFocus();
    try {
      const res = await api.review_card(goal.goal_id, card.id, ratingValue);
      const rev = res && res.review ? res.review : null;
      session.reviewed += 1;
      if (Object.prototype.hasOwnProperty.call(session.counts, ratingValue)) {
        session.counts[ratingValue] += 1;
      }
      if (ratingValue === 1 && session.againIds.indexOf(card.id) === -1) {
        session.againIds.push(card.id);
      }
      session.revealed = false;
      session.currentCardId = null;
      session.lastFeedback = rev
        ? { kind: "review", rating: ratingValue, due: rev.new_due, days: rev.interval_days }
        : { kind: "review_fallback" };
      if (res && res.payload) {
        applyLivePayload(res.payload);
      }
    } catch (err) {
      session.error = err && err.message ? String(err.message) : t("cardsTab.feedbackReviewError");
    } finally {
      cardBusy = false;
      renderPreservingFocus();
    }
  }

  async function flagCurrentCard() {
    const api = getDesktopApi();
    const goal = getActiveGoal();
    if (!api || !goal || cardBusy || typeof api.flag_card !== "function") return;
    const session = ensureCardSession(goal);
    const card = getCurrentSessionCard(goal);
    if (!card || !session) return;

    cardBusy = true;
    session.error = "";
    renderPreservingFocus();
    try {
      const res = await api.flag_card(goal.goal_id, card.id, true);
      if (session.flaggedIds.indexOf(card.id) === -1) {
        session.flaggedIds.push(card.id);
      }
      if (session.deferredIds.indexOf(card.id) === -1) {
        session.deferredIds.push(card.id);
      }
      session.revealed = false;
      session.currentCardId = null;
      session.lastFeedback = { kind: "flagged", cardId: card.id };
      if (res && res.payload) {
        applyLivePayload(res.payload);
      }
    } catch (err) {
      session.error = err && err.message ? String(err.message) : t("cardsTab.feedbackFlagError");
    } finally {
      cardBusy = false;
      renderPreservingFocus();
    }
  }

  let layoutCache = { width: 1000, height: 500, tierNums: [], padX: 32, nodeW: 212, colGap: 72, positions: {} };
  let currentSvgViewport = null;
  let currentSvgRoot = null;

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const key of Object.keys(attrs)) {
        if (key === "className") {
          node.className = attrs[key];
        } else if (key.startsWith("on") && typeof attrs[key] === "function") {
          node.addEventListener(key.slice(2).toLowerCase(), attrs[key]);
        } else if (attrs[key] !== null && attrs[key] !== undefined) {
          node.setAttribute(key, String(attrs[key]));
        }
      }
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const key of Object.keys(attrs)) {
        if (attrs[key] !== null && attrs[key] !== undefined) {
          node.setAttribute(key, String(attrs[key]));
        }
      }
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function makeLogoMark() {
    const svg = svgEl("svg", { viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", "stroke-width": 1.5 });
    svg.appendChild(svgEl("circle", { cx: 3, cy: 8, r: 1.75 }));
    svg.appendChild(svgEl("circle", { cx: 12.5, cy: 3.5, r: 1.75 }));
    svg.appendChild(svgEl("circle", { cx: 12.5, cy: 12.5, r: 1.75 }));
    svg.appendChild(svgEl("path", { d: "M4.6 7.2L10.9 4.3M4.6 8.8L10.9 11.7", "stroke-linecap": "round" }));
    return svg;
  }

  function makeCheckIcon() {
    const svg = svgEl("svg", { width: 10, height: 10, viewBox: "0 0 12 12", fill: "none", stroke: "currentColor", "stroke-width": 1.75 });
    svg.appendChild(svgEl("path", { d: "M2.5 6.2L5 8.7L9.5 3.5", "stroke-linecap": "round", "stroke-linejoin": "round" }));
    return svg;
  }

  function makeRefreshIcon() {
    const svg = svgEl("svg", { class: "refresh-icon", viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", "stroke-width": 1.5 });
    svg.appendChild(svgEl("path", { d: "M13.5 8a5.5 5.5 0 1 1-1.6-3.9", "stroke-linecap": "round" }));
    svg.appendChild(svgEl("path", { d: "M13.5 2.5v3h-3", "stroke-linecap": "round", "stroke-linejoin": "round" }));
    return svg;
  }

  function buildHeaderActions() {
    const wrap = el("div", { className: "header-actions" });
    const statusNode = el(
      "span",
      { id: "sync-status", className: syncError ? "sync-status mono error" : "sync-status mono" },
      getSyncStatusText()
    );
    wrap.appendChild(statusNode);

    const refreshBtn = el("button", {
      type: "button",
      id: "refresh-btn",
      title: t("header.refreshTitle"),
      onClick: function () { triggerRefresh({ manual: true }); }
    });
    refreshBtn.disabled = isRefreshing;
    refreshBtn.appendChild(makeRefreshIcon());
    refreshBtn.appendChild(document.createTextNode(t("header.refresh")));
    wrap.appendChild(refreshBtn);
    return wrap;
  }

  function ownGet(map, key, fallback) {
    return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : fallback;
  }

  function statusColorVar(status) {
    return "var(--st-" + (STATUS_ORDER.indexOf(status) !== -1 ? status : "locked") + ")";
  }

  function tierCode(num) {
    return num < 10 ? "0" + num : String(num);
  }

  function getActiveGoal() {
    if (!payload.goals || !payload.goals.length) return null;
    return payload.goals.find(function (g) { return g.goal_id === state.goalId; }) || payload.goals[0];
  }

  function wrapLines(text, maxChars, maxLines) {
    const words = String(text || "").split(/\s+/).filter(Boolean);
    const lines = [];
    let current = "";
    for (let i = 0; i < words.length; i += 1) {
      const w = words[i];
      const next = current ? current + " " + w : w;
      if (next.length <= maxChars) {
        current = next;
      } else {
        if (current) lines.push(current);
        current = w.length > maxChars ? w.slice(0, maxChars - 1) + "…" : w;
      }
      if (lines.length === maxLines) break;
    }
    if (lines.length < maxLines && current) lines.push(current);
    const joined = lines.join(" ").length;
    if (String(text || "").length > joined && lines.length > 0) {
      const last = lines[lines.length - 1];
      if (!last.endsWith("…")) {
        lines[lines.length - 1] = last.length >= maxChars ? last.slice(0, maxChars - 1) + "…" : last + "…";
      }
    }
    return lines;
  }

  function collectRelated(goal, startId) {
    const nodeMap = {};
    goal.nodes.forEach(function (n) { nodeMap[n.id] = n; });
    const anc = new Set();
    const desc = new Set();
    function walk(id, field, visited) {
      // Iterative traversal with cycle guard prevents stack overflow on cyclic roadmaps.
      const stack = [id];
      while (stack.length > 0) {
        const currentId = stack.pop();
        const item = nodeMap[currentId];
        if (!item) continue;
        const neighbors = item[field] || [];
        for (let i = 0; i < neighbors.length; i += 1) {
          const nextId = neighbors[i];
          if (nextId !== startId && !visited.has(nextId)) {
            visited.add(nextId);
            stack.push(nextId);
          }
        }
      }
    }
    if (startId && nodeMap[startId]) {
      walk(startId, "prerequisites", anc);
      walk(startId, "dependents", desc);
    }
    return { anc: anc, desc: desc };
  }

  function computeLayout(goal) {
    const nodeW = 212;
    const nodeH = 64;
    const colGap = 72;
    const rowGap = 16;
    const padX = 32;
    const padY = 56;

    const tiers = {};
    goal.nodes.forEach(function (n) {
      if (!tiers[n.tier]) tiers[n.tier] = [];
      tiers[n.tier].push(n);
    });
    const tierNums = Object.keys(tiers).map(Number).sort(function (a, b) { return a - b; });
    const weightRank = { high: 0, medium: 1, low: 2 };
    let maxRows = 1;
    tierNums.forEach(function (tNum) {
      tiers[tNum].sort(function (a, b) {
        const wa = ownGet(weightRank, a.exam_weight, 3);
        const wb = ownGet(weightRank, b.exam_weight, 3);
        if (wa !== wb) return wa - wb;
        return a.id.localeCompare(b.id);
      });
      if (tiers[tNum].length > maxRows) maxRows = tiers[tNum].length;
    });

    const contentH = maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap;
    const positions = {};
    tierNums.forEach(function (tNum, colIdx) {
      const list = tiers[tNum];
      const colH = list.length * nodeH + Math.max(0, list.length - 1) * rowGap;
      const startY = padY + (contentH - colH) / 2;
      const x = padX + colIdx * (nodeW + colGap);
      list.forEach(function (n, rowIdx) {
        positions[n.id] = {
          x: x,
          y: startY + rowIdx * (nodeH + rowGap),
          w: nodeW,
          h: nodeH,
          tier: tNum
        };
      });
    });

    return {
      width: Math.max(480, padX * 2 + tierNums.length * nodeW + Math.max(0, tierNums.length - 1) * colGap),
      height: Math.max(320, padY + contentH + 36),
      tierNums: tierNums,
      padX: padX,
      nodeW: nodeW,
      colGap: colGap,
      positions: positions
    };
  }

  function applyTransform() {
    if (!currentSvgRoot) return;
    currentSvgRoot.setAttribute(
      "transform",
      "translate(" + state.panX.toFixed(1) + "," + state.panY.toFixed(1) + ") scale(" + state.zoom.toFixed(3) + ")"
    );
  }

  function fitGraph() {
    if (!currentSvgViewport) return;
    const rect = currentSvgViewport.getBoundingClientRect();
    const vw = rect.width || 800;
    const vh = rect.height || 520;
    const sx = (vw - 32) / layoutCache.width;
    const sy = (vh - 32) / layoutCache.height;
    state.zoom = Math.max(0.28, Math.min(1.12, Math.min(sx, sy)));
    state.panX = (vw - layoutCache.width * state.zoom) / 2;
    state.panY = (vh - layoutCache.height * state.zoom) / 2;
    state.hasManualView = true;
    applyTransform();
  }

  function centerOnNode(nodeId) {
    const pos = layoutCache.positions[nodeId];
    if (!pos || !currentSvgViewport) return;
    const rect = currentSvgViewport.getBoundingClientRect();
    const vw = rect.width || 800;
    const vh = rect.height || 520;
    state.zoom = Math.max(0.75, Math.min(1.08, state.zoom));
    state.panX = vw / 2 - (pos.x + pos.w / 2) * state.zoom;
    state.panY = vh / 2 - (pos.y + pos.h / 2) * state.zoom;
    state.hasManualView = true;
    applyTransform();
  }

  function applySelectionInPlace(goal, nodeId, shouldCenter) {
    state.selectedNodeId = nodeId;
    if (currentSvgRoot && goal) {
      const related = collectRelated(goal, state.selectedNodeId);
      const hasSelection = Boolean(state.selectedNodeId);
      const hasFilter = state.statusFilter !== "all" || state.highWeightOnly || Boolean(state.search.trim());
      const visibleMap = {};
      goal.nodes.forEach(function (n) { visibleMap[n.id] = nodeMatchesFilters(n); });

      const edgeEls = currentSvgRoot.querySelectorAll(".edge-path");
      for (let i = 0; i < edgeEls.length; i += 1) {
        const edgeEl = edgeEls[i];
        const fromId = edgeEl.getAttribute("data-from");
        const toId = edgeEl.getAttribute("data-to");
        let cls = "edge-path";
        if (hasSelection) {
          const inAnc = (toId === state.selectedNodeId || related.anc.has(toId)) && related.anc.has(fromId);
          const inDesc = (fromId === state.selectedNodeId || related.desc.has(fromId)) && related.desc.has(toId);
          if (inAnc) cls += " anc";
          else if (inDesc) cls += " desc";
          else cls += " dimmed";
        } else if (hasFilter && (!visibleMap[fromId] || !visibleMap[toId])) {
          cls += " dimmed";
        }
        edgeEl.setAttribute("class", cls);
      }

      const nodeEls = currentSvgRoot.querySelectorAll(".node-group");
      for (let i = 0; i < nodeEls.length; i += 1) {
        const nodeEl = nodeEls[i];
        const nid = nodeEl.getAttribute("data-node-id");
        const isSelected = nid === state.selectedNodeId;
        const isAnc = related.anc.has(nid);
        const isDesc = related.desc.has(nid);
        const isRel = isSelected || isAnc || isDesc;
        let gCls = "node-group";
        if (isSelected) gCls += " selected";
        else if (isAnc) gCls += " anc";
        else if (isDesc) gCls += " desc";
        if ((hasSelection && !isRel) || (!hasSelection && hasFilter && !visibleMap[nid])) {
          gCls += " dimmed";
        }
        nodeEl.setAttribute("class", gCls);
        const rectEl = nodeEl.querySelector(".node-rect");
        if (rectEl) {
          rectEl.setAttribute("fill", isSelected ? "var(--node-fill-active)" : "var(--node-fill)");
          rectEl.setAttribute("stroke-width", isSelected ? "1.5" : "1");
        }
      }
    }

    const sidebarItems = document.querySelectorAll(".nav-row.compact[data-node-id]");
    for (let i = 0; i < sidebarItems.length; i += 1) {
      const item = sidebarItems[i];
      if (item.getAttribute("data-node-id") === state.selectedNodeId) {
        item.classList.add("active");
      } else {
        item.classList.remove("active");
      }
    }

    const ws = document.querySelector(".workspace-grid");
    const oldInspector = ws ? ws.querySelector(".inspector") : null;
    if (ws && oldInspector && goal) {
      ws.replaceChild(buildInspector(goal, true), oldInspector);
    }

    if (shouldCenter && nodeId) {
      requestAnimationFrame(function () { centerOnNode(nodeId); });
    }
  }

  function selectNode(nodeId, shouldCenter) {
    const goal = getActiveGoal();
    if (goal && currentSvgRoot) {
      applySelectionInPlace(goal, nodeId, shouldCenter);
      return;
    }
    state.selectedNodeId = nodeId;
    render();
    if (shouldCenter) {
      requestAnimationFrame(function () { centerOnNode(nodeId); });
    }
  }

  function nodeMatchesFilters(node) {
    if (state.statusFilter !== "all" && node.status !== state.statusFilter) return false;
    if (state.highWeightOnly && node.exam_weight !== "high") return false;
    if (state.search.trim()) {
      const q = state.search.trim().toLowerCase();
      if (!node.title.toLowerCase().includes(q) && !node.id.toLowerCase().includes(q)) return false;
    }
    return true;
  }

  function buildSidebar(goal) {
    const aside = el("aside", { className: "sidebar" });

    if (isFramelessRuntime()) {
      const brand = el("div", { className: "brand compact" });
      brand.appendChild(makeLogoMark());
      brand.appendChild(el("span", { className: "brand-name compact" }, goal ? goal.domain : t("sidebar.workspace")));
      if (payload.demo_mode) {
        brand.appendChild(el("span", { className: "demo-pill mono" }, t("sidebar.demoBadge")));
      }
      aside.appendChild(brand);
    } else {
      const brand = el("div", { className: "brand" });
      brand.appendChild(makeLogoMark());
      brand.appendChild(el("span", { className: "brand-name" }, "CogniTutor"));
      if (payload.demo_mode) {
        brand.appendChild(el("span", { className: "demo-pill mono" }, t("sidebar.demoBadge")));
      }
      aside.appendChild(brand);
    }

    const goalsGroup = el("div", { className: "nav-group" });
    goalsGroup.appendChild(el("div", { className: "nav-label" }, t("sidebar.goals")));
    if (!payload.goals.length) {
      goalsGroup.appendChild(el("div", { className: "snapshot-date" }, t("sidebar.emptyGoals")));
    } else {
      payload.goals.forEach(function (g) {
        const isActive = goal && g.goal_id === goal.goal_id;
        const row = el("button", {
          type: "button",
          className: "nav-row" + (isActive ? " active" : ""),
          onClick: function () {
            state.goalId = g.goal_id;
            state.selectedNodeId = null;
            state.hasManualView = false;
            render();
          }
        });
        row.appendChild(el("span", { className: "nav-row-label" }, g.title));
        row.appendChild(el(
          "span",
          { className: "nav-row-count mono" },
          g.status_counts.mastered + "/" + g.status_counts.total
        ));
        goalsGroup.appendChild(row);
      });
    }
    aside.appendChild(goalsGroup);

    if (goal) {
      const fringeNodes = goal.nodes.filter(function (n) { return n.in_outer_fringe; });
      const fringeGroup = el("div", { className: "nav-group" });
      fringeGroup.appendChild(el("div", { className: "nav-label" }, t("sidebar.availableNow")));
      if (!fringeNodes.length) {
        fringeGroup.appendChild(el("div", { className: "snapshot-date" }, t("sidebar.noUnlocked")));
      } else {
        fringeNodes.slice(0, 6).forEach(function (n) {
          const isSelected = state.selectedNodeId === n.id;
          const row = el("button", {
            type: "button",
            className: "nav-row compact" + (isSelected ? " active" : ""),
            "data-node-id": n.id,
            onClick: function () { selectNode(n.id, true); }
          });
          const dot = el("span", { className: "status-dot" });
          dot.style.background = statusColorVar(n.status);
          row.appendChild(dot);
          row.appendChild(el("span", { className: "nav-row-label" }, n.title));
          fringeGroup.appendChild(row);
        });
      }
      aside.appendChild(fringeGroup);

      const metaGroup = el("div", { className: "nav-group" });
      metaGroup.appendChild(el("div", { className: "nav-label" }, t("sidebar.goalDetails")));
      const metaList = el("div", { className: "meta-list" });
      const deadlineText = goal.deadline
        ? goal.deadline + " (" + (goal.days_left >= 0 ? goal.days_left + " " + t("sidebar.daysShort") : t("sidebar.overdue")) + ")"
        : t("sidebar.notSet");
      const rows = [
        [t("sidebar.domain"), goal.domain],
        [t("sidebar.deadline"), deadlineText],
        [t("sidebar.retention"), Math.round(goal.desired_retention * 100) + "%"],
        [t("sidebar.cards"), String(goal.cards_total)]
      ];
      rows.forEach(function (pair) {
        const mr = el("div", { className: "meta-row" });
        mr.appendChild(el("span", { className: "meta-k" }, pair[0]));
        mr.appendChild(el("span", { className: "meta-v mono" }, pair[1]));
        metaList.appendChild(mr);
      });
      metaGroup.appendChild(metaList);
      aside.appendChild(metaGroup);
    }

    const footer = el("div", { className: "sidebar-footer" });
    footer.appendChild(el(
      "div",
      { className: "snapshot-date mono" },
      payload.demo_mode
        ? t("sidebar.demoSnapshot", { date: payload.generated_at })
        : t("sidebar.snapshot", { date: payload.generated_at })
    ));

    const footerControls = el("div", { className: "footer-controls" });
    footerControls.appendChild(el("button", {
      type: "button",
      onClick: function () { setTheme(state.theme === "dark" ? "light" : "dark"); }
    }, state.theme === "dark" ? t("sidebar.lightTheme") : t("sidebar.darkTheme")));

    const langSwitch = el("div", {
      className: "lang-switch",
      role: "group",
      "aria-label": t("sidebar.langLabel")
    });
    ["ru", "en"].forEach(function (code) {
      langSwitch.appendChild(el("button", {
        type: "button",
        className: "lang-btn mono" + (state.lang === code ? " active" : ""),
        "data-lang": code,
        "aria-pressed": state.lang === code ? "true" : "false",
        onClick: function () { setLang(code); }
      }, code.toUpperCase()));
    });
    footerControls.appendChild(langSwitch);
    footer.appendChild(footerControls);
    aside.appendChild(footer);

    return aside;
  }

  function buildHeader(goal) {
    const header = el("header", { className: "header-row" });
    const titleBlock = el("div", { className: "header-title-block" });
    titleBlock.appendChild(el("h1", { className: "header-title" }, goal.title));
    if (goal.why) {
      titleBlock.appendChild(el("p", { className: "header-why" }, t("header.why", { why: goal.why })));
    }

    const counts = goal.status_counts;
    const total = counts.total || 0;
    const pct = total > 0 ? Math.round((counts.mastered / total) * 100) : 0;
    const progressWrap = el("div", { className: "progress-wrap" });
    const track = el("div", { className: "progress-track" });
    if (total > 0) {
      STATUS_ORDER.forEach(function (st) {
        const val = counts[st] || 0;
        if (!val) return;
        const seg = el("div", { className: "progress-seg", title: statusLabel(st) + ": " + val });
        seg.style.width = ((val / total) * 100).toFixed(2) + "%";
        seg.style.background = statusColorVar(st);
        track.appendChild(seg);
      });
    }
    progressWrap.appendChild(track);
    progressWrap.appendChild(el("span", { className: "progress-pct mono" }, pct + "%"));
    titleBlock.appendChild(progressWrap);
    header.appendChild(titleBlock);

    const dueTotal = goal.due.errors.length + goal.due.nodes.length + goal.due.cards.length;
    const right = el("div", { className: "header-right" });
    right.appendChild(buildHeaderActions());

    const metrics = el("div", { className: "metrics-strip" });
    const items = [
      [t("header.mastered"), counts.mastered + " / " + total, ""],
      [t("header.dueToday"), String(dueTotal), dueTotal > 0 ? "accent" : ""],
      [t("header.openErrors"), String(goal.error_summary.open), goal.error_summary.hypercorrection_open > 0 ? "warn" : ""]
    ];
    items.forEach(function (it) {
      const box = el("div", { className: "metric" });
      box.appendChild(el("span", { className: "metric-label" }, it[0]));
      box.appendChild(el("span", { className: "metric-value mono" + (it[2] ? " " + it[2] : "") }, it[1]));
      metrics.appendChild(box);
    });
    right.appendChild(metrics);
    header.appendChild(right);

    return header;
  }

  function buildGraphPanel(goal) {
    const panel = el("div", { className: "panel" });
    const toolbar = el("div", { className: "graph-toolbar" });

    const filters = el("div", { className: "toolbar-group" });
    filters.appendChild(el("button", {
      type: "button",
      className: "filter-btn" + (state.statusFilter === "all" ? " active" : ""),
      onClick: function () { state.statusFilter = "all"; render(); }
    }, t("graph.all", { count: goal.nodes.length })));

    STATUS_ORDER.forEach(function (st) {
      const cnt = goal.status_counts[st] || 0;
      if (!cnt) return;
      const btn = el("button", {
        type: "button",
        className: "filter-btn" + (state.statusFilter === st ? " active" : ""),
        onClick: function () { state.statusFilter = st; render(); }
      });
      const dot = el("span", { className: "status-dot" });
      dot.style.background = statusColorVar(st);
      btn.appendChild(dot);
      btn.appendChild(document.createTextNode(statusLabel(st) + " " + cnt));
      filters.appendChild(btn);
    });
    toolbar.appendChild(filters);

    const tools = el("div", { className: "toolbar-group" });
    const highLabel = el("label", { className: "toggle-label" });
    const highBox = el("input", {
      type: "checkbox",
      className: "toggle-input",
      onChange: function (ev) { state.highWeightOnly = Boolean(ev.target.checked); render(); }
    });
    highBox.checked = state.highWeightOnly;
    const toggleSwitch = el("span", { className: "toggle-switch", "aria-hidden": "true" });
    toggleSwitch.appendChild(el("span", { className: "toggle-knob" }));
    highLabel.appendChild(highBox);
    highLabel.appendChild(toggleSwitch);
    highLabel.appendChild(document.createTextNode(t("graph.highWeight")));
    tools.appendChild(highLabel);

    tools.appendChild(el("input", {
      type: "text",
      id: "topic-search",
      placeholder: t("graph.searchPlaceholder"),
      value: state.search,
      onInput: function (ev) {
        state.search = ev.target.value;
        renderGraphSvgOnly(goal);
      }
    }));

    tools.appendChild(el("button", {
      type: "button",
      className: "icon-btn",
      title: t("graph.zoomOut"),
      onClick: function () { state.zoom = Math.max(0.25, state.zoom / 1.18); state.hasManualView = true; applyTransform(); }
    }, "−"));
    tools.appendChild(el("button", {
      type: "button",
      className: "icon-btn",
      title: t("graph.zoomIn"),
      onClick: function () { state.zoom = Math.min(2.2, state.zoom * 1.18); state.hasManualView = true; applyTransform(); }
    }, "+"));
    tools.appendChild(el("button", {
      type: "button",
      onClick: function () { fitGraph(); }
    }, t("graph.fit")));
    tools.appendChild(el("button", {
      type: "button",
      className: "mono",
      onClick: function () { state.zoom = 1; state.panX = 24; state.panY = 24; state.hasManualView = true; applyTransform(); }
    }, "100%"));
    toolbar.appendChild(tools);
    panel.appendChild(toolbar);

    const viewport = el("div", { className: "graph-viewport", id: "graph-viewport" });
    currentSvgViewport = viewport;

    let dragging = false;
    let didDrag = false;
    let activePointerId = null;
    let dragStartX = 0;
    let dragStartY = 0;
    let startPanX = 0;
    let startPanY = 0;

    function releaseDragCapture() {
      if (activePointerId !== null) {
        try {
          if (viewport.hasPointerCapture && viewport.hasPointerCapture(activePointerId)) {
            viewport.releasePointerCapture(activePointerId);
          }
        } catch (_err) {
          // Ignore capture release errors if pointer was already lost.
        }
        activePointerId = null;
      }
    }

    viewport.addEventListener("pointerdown", function (ev) {
      if (ev.button !== 0) return;
      if (ev.target && ev.target.closest && ev.target.closest(".node-group")) return;
      dragging = true;
      didDrag = false;
      activePointerId = ev.pointerId;
      dragStartX = ev.clientX;
      dragStartY = ev.clientY;
      startPanX = state.panX;
      startPanY = state.panY;
      try {
        viewport.setPointerCapture(ev.pointerId);
      } catch (_err) {
        // Synthetic pointer events without active capture still work for click-to-deselect.
      }
    });
    viewport.addEventListener("pointermove", function (ev) {
      if (!dragging) return;
      const dx = ev.clientX - dragStartX;
      const dy = ev.clientY - dragStartY;
      if (!didDrag && Math.hypot(dx, dy) > 4) {
        didDrag = true;
        viewport.classList.add("dragging");
      }
      if (!didDrag) return;
      state.panX = startPanX + dx;
      state.panY = startPanY + dy;
      state.hasManualView = true;
      applyTransform();
    });
    viewport.addEventListener("pointerup", function () {
      if (!dragging) return;
      const wasClick = !didDrag;
      dragging = false;
      didDrag = false;
      viewport.classList.remove("dragging");
      releaseDragCapture();
      // Handle background deselect on pointerup because setPointerCapture redirects click to viewport.
      if (wasClick && state.selectedNodeId) {
        applySelectionInPlace(goal, null, false);
      }
    });
    viewport.addEventListener("pointercancel", function () {
      dragging = false;
      didDrag = false;
      viewport.classList.remove("dragging");
      releaseDragCapture();
    });
    viewport.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      const rect = viewport.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      const factor = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
      const nextZoom = Math.max(0.25, Math.min(2.2, state.zoom * factor));
      state.panX = mx - ((mx - state.panX) / state.zoom) * nextZoom;
      state.panY = my - ((my - state.panY) / state.zoom) * nextZoom;
      state.zoom = nextZoom;
      state.hasManualView = true;
      applyTransform();
    }, { passive: false });

    panel.appendChild(viewport);
    renderGraphSvgOnly(goal);

    const footer = el("div", { className: "graph-footer" });
    const legend = el("div", { className: "legend-group" });
    const l1 = el("span", { className: "legend-item" });
    const s1 = el("span", { className: "legend-line" });
    s1.style.background = "var(--edge-anc)";
    l1.appendChild(s1);
    l1.appendChild(document.createTextNode(t("graph.legendPrereq")));
    legend.appendChild(l1);

    const l2 = el("span", { className: "legend-item" });
    const s2 = el("span", { className: "legend-line" });
    s2.style.background = "var(--edge-desc)";
    l2.appendChild(s2);
    l2.appendChild(document.createTextNode(t("graph.legendUnlocks")));
    legend.appendChild(l2);
    footer.appendChild(legend);
    footer.appendChild(el("span", null, t("graph.footerHint")));
    panel.appendChild(footer);

    return panel;
  }

  function renderGraphSvgOnly(goal) {
    if (!currentSvgViewport) return;
    currentSvgViewport.textContent = "";

    if (!goal.nodes.length) {
      currentSvgRoot = null;
      const emptyBox = el("div", { className: "empty-state" });
      emptyBox.appendChild(el("p", { className: "muted" }, t("graph.emptyNodes")));
      currentSvgViewport.appendChild(emptyBox);
      return;
    }

    layoutCache = computeLayout(goal);
    const svg = svgEl("svg");

    const defs = svgEl("defs");
    const pat = svgEl("pattern", { id: "grid-dots", width: 24, height: 24, patternUnits: "userSpaceOnUse" });
    pat.appendChild(svgEl("circle", { cx: 1, cy: 1, r: 1, fill: "var(--grid-dot)" }));
    defs.appendChild(pat);
    svg.appendChild(defs);
    svg.appendChild(svgEl("rect", { x: 0, y: 0, width: "100%", height: "100%", fill: "url(#grid-dots)" }));

    const rootG = svgEl("g");
    currentSvgRoot = rootG;

    layoutCache.tierNums.forEach(function (tNum, idx) {
      const colX = layoutCache.padX + idx * (layoutCache.nodeW + layoutCache.colGap);
      const centerX = colX + layoutCache.nodeW / 2;
      rootG.appendChild(svgEl("line", {
        x1: centerX, y1: 40, x2: centerX, y2: layoutCache.height - 16,
        stroke: "var(--guide-line)", "stroke-width": 1
      }));
      rootG.appendChild(svgEl("text", {
        x: centerX,
        y: 26,
        "text-anchor": "middle",
        "font-size": 12,
        "font-family": "ui-monospace, Consolas, monospace",
        fill: "var(--text-muted)"
      }, tierCode(tNum)));
    });

    const related = collectRelated(goal, state.selectedNodeId);
    const hasSelection = Boolean(state.selectedNodeId);
    const hasFilter = state.statusFilter !== "all" || state.highWeightOnly || Boolean(state.search.trim());
    const visibleMap = {};
    goal.nodes.forEach(function (n) { visibleMap[n.id] = nodeMatchesFilters(n); });

    goal.edges.forEach(function (edge) {
      const fromPos = layoutCache.positions[edge.from];
      const toPos = layoutCache.positions[edge.to];
      if (!fromPos || !toPos) return;
      const x1 = fromPos.x + fromPos.w;
      const y1 = fromPos.y + fromPos.h / 2;
      const x2 = toPos.x;
      const y2 = toPos.y + toPos.h / 2;
      const dx = Math.max(28, (x2 - x1) * 0.48);
      const d = "M " + x1 + " " + y1 + " C " + (x1 + dx) + " " + y1 + ", " + (x2 - dx) + " " + y2 + ", " + x2 + " " + y2;

      let cls = "edge-path";
      if (hasSelection) {
        const inAnc = (edge.to === state.selectedNodeId || related.anc.has(edge.to)) && related.anc.has(edge.from);
        const inDesc = (edge.from === state.selectedNodeId || related.desc.has(edge.from)) && related.desc.has(edge.to);
        if (inAnc) cls += " anc";
        else if (inDesc) cls += " desc";
        else cls += " dimmed";
      } else if (hasFilter && (!visibleMap[edge.from] || !visibleMap[edge.to])) {
        cls += " dimmed";
      }
      rootG.appendChild(svgEl("path", { d: d, class: cls, "data-from": edge.from, "data-to": edge.to }));
    });

    goal.nodes.forEach(function (n) {
      const pos = layoutCache.positions[n.id];
      if (!pos) return;
      const isSelected = n.id === state.selectedNodeId;
      const isAnc = related.anc.has(n.id);
      const isDesc = related.desc.has(n.id);
      const isRel = isSelected || isAnc || isDesc;

      let gCls = "node-group";
      if (isSelected) gCls += " selected";
      else if (isAnc) gCls += " anc";
      else if (isDesc) gCls += " desc";
      if ((hasSelection && !isRel) || (!hasSelection && hasFilter && !visibleMap[n.id])) {
        gCls += " dimmed";
      }
      const g = svgEl("g", {
        transform: "translate(" + pos.x + "," + pos.y + ")",
        class: gCls,
        "data-node-id": n.id
      });
      g.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (state.selectedNodeId === n.id) {
          applySelectionInPlace(goal, null, false);
        } else {
          selectNode(n.id, false);
        }
      });

      const card = svgEl("g", { class: "node-card" });
      card.appendChild(svgEl("rect", {
        class: "node-rect",
        x: 0, y: 0, width: pos.w, height: pos.h, rx: 8,
        fill: isSelected ? "var(--node-fill-active)" : "var(--node-fill)",
        stroke: "var(--node-border)",
        "stroke-width": isSelected ? 1.5 : 1
      }));

      card.appendChild(svgEl("circle", {
        cx: 14, cy: 17, r: 3.5,
        fill: statusColorVar(n.status)
      }));

      const lines = wrapLines(n.title, 25, 2);
      lines.forEach(function (line, i) {
        card.appendChild(svgEl("text", {
          x: 24, y: 21 + i * 15,
          "font-size": 12,
          "font-weight": 500,
          fill: n.status === "locked" ? "var(--text-secondary)" : "var(--text)"
        }, line));
      });

      if (n.exam_weight === "high") {
        card.appendChild(svgEl("text", {
          x: 24, y: 54,
          "font-size": 11,
          "font-family": "ui-monospace, Consolas, monospace",
          fill: "var(--accent)"
        }, t("highBadge")));
      }
      const pct = Math.round(n.bkt_p_mastery * 100);
      card.appendChild(svgEl("text", {
        x: pos.w - 12, y: 54,
        "text-anchor": "end",
        "font-size": 11,
        "font-family": "ui-monospace, Consolas, monospace",
        fill: "var(--text-muted)"
      }, pct + "%"));

      g.appendChild(card);
      rootG.appendChild(g);
    });

    svg.appendChild(rootG);
    currentSvgViewport.appendChild(svg);
    if (!state.hasManualView) {
      requestAnimationFrame(fitGraph);
    } else {
      applyTransform();
    }
  }

  function buildInspector(goal, animate) {
    const panel = el("aside", { className: "panel inspector" + (animate ? " inspector-animate" : "") });
    const node = goal.nodes.find(function (n) { return n.id === state.selectedNodeId; });
    if (!node) {
      panel.appendChild(el("div", { className: "block-label" }, t("inspector.title")));
      panel.appendChild(el("p", { className: "muted" }, t("inspector.emptyHint")));
      return panel;
    }

    const head = el("div");
    const headTop = el("div", { className: "inspector-head-top" });
    headTop.appendChild(el("div", { className: "inspector-id mono" }, node.id));
    const closeBtn = el("button", {
      type: "button",
      className: "inspector-close",
      title: t("inspector.clearSelectionTitle"),
      "aria-label": t("inspector.clearSelectionAria"),
      onClick: function () { applySelectionInPlace(goal, null, false); }
    });
    closeBtn.appendChild(makeTrafficIcon("close"));
    headTop.appendChild(closeBtn);
    head.appendChild(headTop);
    head.appendChild(el("h2", { className: "inspector-title" }, node.title));
    const meta = el("div", { className: "inspector-meta" });
    const dot = el("span", { className: "status-dot" });
    dot.style.background = statusColorVar(node.status);
    meta.appendChild(dot);
    meta.appendChild(document.createTextNode(
      statusLabel(node.status) +
      " · " + levelLabel(node.level) +
      " · " + t("inspector.tier", { tier: tierCode(node.tier) }) +
      " · " + t("inspector.weight", { weight: weightLabel(node.exam_weight) })
    ));
    head.appendChild(meta);
    panel.appendChild(head);

    if (node.wheel_spinning) {
      panel.appendChild(el("div", { className: "warn-note" }, t("inspector.wheelSpinning")));
    }

    const statGrid = el("div", { className: "stat-grid" });
    const statItems = [
      [t("inspector.statBkt"), Math.round(node.bkt_p_mastery * 100) + "%"],
      [t("inspector.statStreak"), String(node.consecutive_correct)],
      [t("inspector.statAttempts"), String(node.attempts_in_window)],
      [t("inspector.statBloom"), node.target_bloom || "—"],
      [t("inspector.statLastStudied"), node.last_studied || "—"],
      [t("inspector.statNextReview"), node.next_review || "—"]
    ];
    statItems.forEach(function (pair) {
      const cell = el("div", { className: "stat-cell" });
      cell.appendChild(el("div", { className: "stat-k" }, pair[0]));
      cell.appendChild(el("div", { className: "stat-v mono" }, pair[1]));
      statGrid.appendChild(cell);
    });
    panel.appendChild(statGrid);

    const gateBlock = el("div");
    const doneCount = GATE_KEYS.filter(function (key) { return Boolean(node.gate && node.gate[key]); }).length;
    gateBlock.appendChild(el(
      "div",
      { className: "block-label" },
      t("inspector.masteryGate", { done: doneCount, total: GATE_KEYS.length })
    ));
    const gateList = el("ul", { className: "gate-list" });
    GATE_KEYS.forEach(function (key) {
      const ok = Boolean(node.gate && node.gate[key]);
      const li = el("li", { className: "gate-row" + (ok ? " ok" : "") });
      const box = el("span", { className: "gate-box" });
      if (ok) box.appendChild(makeCheckIcon());
      li.appendChild(box);
      li.appendChild(el("span", null, t("gates." + key)));
      gateList.appendChild(li);
    });
    gateBlock.appendChild(gateList);
    panel.appendChild(gateBlock);

    function renderLinks(label, ids) {
      const block = el("div");
      block.appendChild(el("div", { className: "block-label" }, label));
      if (!ids.length) {
        block.appendChild(el("p", { className: "muted" }, t("inspector.none")));
      } else {
        const list = el("div", { className: "chip-list" });
        ids.forEach(function (id) {
          const target = goal.nodes.find(function (x) { return x.id === id; });
          list.appendChild(el("button", {
            type: "button",
            className: "chip",
            onClick: function () { selectNode(id, true); }
          }, target ? target.title : id));
        });
        block.appendChild(list);
      }
      panel.appendChild(block);
    }
    renderLinks(t("inspector.prereqs", { count: node.prerequisites.length }), node.prerequisites);
    renderLinks(t("inspector.unlocks", { count: node.dependents.length }), node.dependents);

    const srcBlock = el("div");
    srcBlock.appendChild(el("div", { className: "block-label" }, t("inspector.sources")));
    const allSrc = node.sources_user.map(function (s) { return t("inspector.srcUser", { src: s }); })
      .concat(node.sources_auto.map(function (s) { return t("inspector.srcAuto", { src: s }); }));
    if (!allSrc.length) {
      srcBlock.appendChild(el("p", { className: "muted" }, t("inspector.noSources")));
    } else {
      const ul = el("ul", { className: "plain-list" });
      allSrc.forEach(function (s) { ul.appendChild(el("li", null, s)); });
      srcBlock.appendChild(ul);
    }
    panel.appendChild(srcBlock);

    if (node.benchmark_refs.length) {
      const refBlock = el("div");
      refBlock.appendChild(el("div", { className: "block-label" }, t("inspector.benchmarks")));
      const refs = el("div", { className: "chip-list" });
      node.benchmark_refs.forEach(function (r) {
        refs.appendChild(el("span", { className: "chip mono" }, r));
      });
      refBlock.appendChild(refs);
      panel.appendChild(refBlock);
    }

    return panel;
  }

  function buildNodeChip(nodeId) {
    return el("button", {
      type: "button",
      className: "chip mono",
      onClick: function () { selectNode(nodeId, true); }
    }, nodeId);
  }

  function buildReadOnlyCardsTable(cards) {
    if (!cards.length) {
      return el("p", { className: "muted" }, t("cardsTab.emptyCards"));
    }
    const wrap = el("div", { className: "table-wrap" });
    const tbl = el("table");
    const thead = el("thead");
    const hr = el("tr");
    [
      t("cardsTab.colNode"),
      t("cardsTab.colType"),
      t("cardsTab.colFront"),
      t("cardsTab.colBack"),
      t("cardsTab.colState"),
      t("cardsTab.colDue")
    ].forEach(function (h) {
      hr.appendChild(el("th", null, h));
    });
    thead.appendChild(hr);
    tbl.appendChild(thead);
    const tbody = el("tbody");
    cards.forEach(function (c) {
      const tr = el("tr");
      const tdNode = el("td");
      tdNode.appendChild(buildNodeChip(c.node_id || ""));
      tr.appendChild(tdNode);
      tr.appendChild(el("td", null, c.type || "—"));
      tr.appendChild(el("td", { className: "cell-pre" }, c.front || c.id || "—"));
      tr.appendChild(el("td", { className: "cell-pre" }, c.back || "—"));
      const tdState = el("td");
      const badges = el("div", { className: "chip-list" });
      badges.appendChild(el(
        "span",
        { className: "card-badge" + (c.is_due ? " due" : "") },
        cardStateLabel(c.state)
      ));
      if (c.flagged_for_review) {
        badges.appendChild(el("span", { className: "card-badge flagged" }, t("cardsTab.flaggedBadge")));
      }
      tdState.appendChild(badges);
      tr.appendChild(tdState);
      tr.appendChild(el("td", { className: "mono" }, c.due || "—"));
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
    return wrap;
  }

  function buildSessionBreakdown(session) {
    return [1, 2, 3, 4].map(function (val) {
      return ratingLabel(val) + ": " + (session.counts[val] || 0);
    }).join(" · ");
  }

  function buildFlagButton(disabled) {
    const btn = el("button", {
      type: "button",
      className: "flag-btn",
      onClick: function () { flagCurrentCard(); }
    });
    btn.disabled = Boolean(disabled);
    btn.appendChild(makeFlagIcon());
    btn.appendChild(document.createTextNode(t("cardsTab.flagForTutor")));
    return btn;
  }

  function buildCardsTab(panel, goal) {
    const allCards = Array.isArray(goal.cards) ? goal.cards : goal.due.cards;
    const api = getDesktopApi();

    if (!api) {
      panel.appendChild(el("p", { className: "tab-note" }, t("cardsTab.staticNote")));
      panel.appendChild(buildReadOnlyCardsTable(allCards));
      return panel;
    }

    const session = ensureCardSession(goal);
    const queue = getSessionDueCards(goal, session);
    const aiReviewIds = collectAiReviewIds(goal, session);
    const wrap = el("div", { className: "trainer-wrap" });

    const remainingCap = Math.max(0, session.cap - session.reviewed);
    const sessionTarget = session.reviewed + Math.min(queue.length, remainingCap);
    const topBar = el("div", { className: "trainer-topbar" });
    const progressLabel = t("cardsTab.session", { done: session.reviewed, target: sessionTarget }) +
      " · " + t("cardsTab.dueNow", { count: queue.length }) +
      (queue.length > remainingCap ? t("cardsTab.dailyCapSuffix", { cap: DAILY_CARD_LIMIT }) : "");
    topBar.appendChild(el("span", { className: "mono" }, progressLabel));
    if (session.reviewed > 0 || aiReviewIds.length > 0) {
      const statParts = [];
      if (session.reviewed > 0) statParts.push(buildSessionBreakdown(session));
      if (aiReviewIds.length > 0) statParts.push(t("cardsTab.flaggedBadge") + ": " + aiReviewIds.length);
      topBar.appendChild(el("span", { className: "trainer-stats mono" }, statParts.join(" · ")));
    }
    wrap.appendChild(topBar);

    const feedbackText = formatFeedbackText(session.lastFeedback);
    if (feedbackText) {
      const fbCls = session.lastFeedback && session.lastFeedback.kind === "flagged"
        ? "trainer-feedback flag mono"
        : "trainer-feedback mono";
      wrap.appendChild(el("div", { className: fbCls }, feedbackText));
    }
    if (session.error) {
      wrap.appendChild(el("div", { className: "warn-note" }, session.error));
    }

    if (!queue.length) {
      const box = el("div", { className: "trainer-summary" });
      box.appendChild(el(
        "h3",
        null,
        session.reviewed > 0 || session.flaggedIds.length > 0
          ? t("cardsTab.allDoneTitle")
          : t("cardsTab.noneDueTitle")
      ));
      if (session.reviewed > 0) {
        box.appendChild(el("p", { className: "muted mono" }, buildSessionBreakdown(session)));
      }
      if (aiReviewIds.length) {
        box.appendChild(el(
          "p",
          { className: "muted mono" },
          t("cardsTab.aiReviewList", { ids: aiReviewIds.join(", ") })
        ));
      }
      wrap.appendChild(box);
      if (allCards.length) {
        wrap.appendChild(el("div", { className: "block-label" }, t("cardsTab.allGoalCards", { count: allCards.length })));
        wrap.appendChild(buildReadOnlyCardsTable(allCards));
      }
      panel.appendChild(wrap);
      return panel;
    }

    if (session.reviewed >= session.cap) {
      const box = el("div", { className: "trainer-summary" });
      box.appendChild(el("h3", null, t("cardsTab.capReachedTitle", { cap: session.cap })));
      box.appendChild(el(
        "p",
        { className: "muted" },
        t("cardsTab.capReachedBody", { left: queue.length, step: DAILY_CARD_LIMIT })
      ));
      box.appendChild(el("p", { className: "muted mono" }, buildSessionBreakdown(session)));
      if (aiReviewIds.length) {
        box.appendChild(el(
          "p",
          { className: "muted mono" },
          t("cardsTab.aiReviewList", { ids: aiReviewIds.join(", ") })
        ));
      }
      const actions = el("div", { className: "trainer-actions" });
      actions.appendChild(el("button", {
        type: "button",
        className: "primary",
        onClick: function () {
          session.cap += DAILY_CARD_LIMIT;
          renderPreservingFocus();
        }
      }, t("cardsTab.continueBtn", { step: DAILY_CARD_LIMIT })));
      box.appendChild(actions);
      wrap.appendChild(box);
      panel.appendChild(wrap);
      return panel;
    }

    const card = getCurrentSessionCard(goal);
    const cardBox = el("div", { className: "trainer-card" });
    const meta = el("div", { className: "trainer-card-meta" });
    const metaLeft = el("div", { className: "trainer-card-meta-left" });
    metaLeft.appendChild(buildNodeChip(card.node_id || ""));
    metaLeft.appendChild(el("span", { className: "card-badge" }, card.type || "concept"));
    metaLeft.appendChild(el("span", { className: "card-badge due" }, cardStateLabel(card.state)));
    if (card.flagged_for_review) {
      metaLeft.appendChild(el("span", { className: "card-badge flagged" }, t("cardsTab.flaggedBadge")));
    }
    meta.appendChild(metaLeft);
    meta.appendChild(el(
      "span",
      { className: "mono" },
      card.id +
      " · " + t("cardsTab.reps", { count: card.reps || 0 }) +
      " · " + t("cardsTab.lapses", { count: card.lapses || 0 }) +
      (card.due ? " · " + t("cardsTab.duePrefix", { date: card.due }) : "")
    ));
    cardBox.appendChild(meta);

    const frontFace = el("div", { className: "card-face" });
    frontFace.appendChild(el("div", { className: "card-face-label" }, t("cardsTab.front")));
    frontFace.appendChild(el("div", { className: "card-face-text" }, card.front || ""));
    cardBox.appendChild(frontFace);

    if (!session.revealed) {
      const actions = el("div", { className: "trainer-actions" });
      const showBtn = el("button", {
        type: "button",
        className: "primary",
        onClick: function () { revealCurrentCard(); }
      }, t("cardsTab.showAnswer"));
      showBtn.disabled = cardBusy;
      actions.appendChild(showBtn);
      actions.appendChild(buildFlagButton(cardBusy));
      actions.appendChild(el("span", { className: "kbd-hint mono" }, t("cardsTab.revealHint")));
      cardBox.appendChild(actions);
    } else {
      const revealBody = el("div", { className: "card-reveal-body" });
      revealBody.appendChild(el("div", { className: "card-divider" }));
      const backFace = el("div", { className: "card-face" });
      backFace.appendChild(el("div", { className: "card-face-label" }, t("cardsTab.back")));
      backFace.appendChild(el("div", { className: "card-face-text" }, card.back || "—"));
      revealBody.appendChild(backFace);

      const ratings = el("div", { className: "rating-grid" });
      [1, 2, 3, 4].forEach(function (val) {
        const btn = el("button", {
          type: "button",
          className: "rating-btn " + RATING_CLASSES[val],
          onClick: function () { submitCardReview(val); }
        }, val + " · " + ratingLabel(val));
        btn.disabled = cardBusy;
        ratings.appendChild(btn);
      });
      revealBody.appendChild(ratings);

      const secondary = el("div", { className: "trainer-actions" });
      secondary.appendChild(buildFlagButton(cardBusy));
      secondary.appendChild(el(
        "span",
        { className: "kbd-hint mono" },
        payload.demo_mode ? t("cardsTab.demoHint") : t("cardsTab.keysHint")
      ));
      revealBody.appendChild(secondary);
      cardBox.appendChild(revealBody);
    }

    wrap.appendChild(cardBox);
    panel.appendChild(wrap);
    return panel;
  }

  function buildBottomTabs(goal) {
    const panel = el("section", { className: "panel tabs-panel" });
    const bar = el("div", { className: "tabs-bar" });
    const dueTotal = goal.due.errors.length + goal.due.nodes.length + goal.due.cards.length;
    const dueCardsCount = goal.due.cards.length;
    const defs = [
      ["due", t("tabs.due", { count: dueTotal })],
      ["cards", t("tabs.cards", { count: dueCardsCount })],
      ["errors", t("tabs.errors", { count: goal.errors.length })],
      ["constraints", t("tabs.constraints", { count: goal.format_constraints.length })]
    ];
    defs.forEach(function (def) {
      bar.appendChild(el("button", {
        type: "button",
        className: state.activeTab === def[0] ? "active" : "",
        onClick: function () { state.activeTab = def[0]; render(); }
      }, def[1]));
    });
    panel.appendChild(bar);

    if (state.activeTab === "cards") {
      return buildCardsTab(panel, goal);
    }

    if (state.activeTab === "due") {
      if (!dueTotal) {
        panel.appendChild(el("p", { className: "muted" }, t("dueTab.empty")));
        return panel;
      }
      const wrap = el("div", { className: "table-wrap" });
      const tbl = el("table");
      const thead = el("thead");
      const hr = el("tr");
      [t("dueTab.colType"), t("dueTab.colNode"), t("dueTab.colDetails"), t("dueTab.colDue")].forEach(function (h) {
        hr.appendChild(el("th", null, h));
      });
      thead.appendChild(hr);
      tbl.appendChild(thead);
      const tbody = el("tbody");

      goal.due.errors.forEach(function (e) {
        const tr = el("tr");
        tr.appendChild(el("td", null, t("dueTab.rowMisconception", { cbm: e.cbm_confidence || "?" })));
        const tdNode = el("td");
        tdNode.appendChild(buildNodeChip(e.node_id));
        tr.appendChild(tdNode);
        tr.appendChild(el("td", null, e.what_happened || e.root_cause || e.id));
        tr.appendChild(el("td", { className: "mono" }, e.hypercorrection_due || "—"));
        tbody.appendChild(tr);
      });
      goal.due.nodes.forEach(function (n) {
        const tr = el("tr");
        tr.appendChild(el("td", null, t("dueTab.rowNode", { status: statusLabel(n.status) })));
        const tdNode = el("td");
        tdNode.appendChild(buildNodeChip(n.id));
        tr.appendChild(tdNode);
        tr.appendChild(el("td", null, (n.reasons || []).join(", ")));
        tr.appendChild(el("td", { className: "mono" }, n.next_review || "—"));
        tbody.appendChild(tr);
      });
      goal.due.cards.forEach(function (c) {
        const tr = el("tr");
        tr.appendChild(el("td", null, t("dueTab.rowCard", { type: c.type })));
        const tdNode = el("td");
        tdNode.appendChild(buildNodeChip(c.node_id));
        tr.appendChild(tdNode);
        tr.appendChild(el("td", null, c.front || c.id));
        tr.appendChild(el("td", { className: "mono" }, c.due || "—"));
        tbody.appendChild(tr);
      });

      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      panel.appendChild(wrap);
      return panel;
    }

    if (state.activeTab === "errors") {
      if (!goal.errors.length) {
        panel.appendChild(el("p", { className: "muted" }, t("errorsTab.empty")));
        return panel;
      }
      const wrap = el("div", { className: "table-wrap" });
      const tbl = el("table");
      const thead = el("thead");
      const hr = el("tr");
      [
        t("errorsTab.colDate"),
        t("errorsTab.colNode"),
        t("errorsTab.colType"),
        t("errorsTab.colCbm"),
        t("errorsTab.colWhat"),
        t("errorsTab.colStatus")
      ].forEach(function (h) { hr.appendChild(el("th", null, h)); });
      thead.appendChild(hr);
      tbl.appendChild(thead);
      const tbody = el("tbody");
      goal.errors.forEach(function (e) {
        const tr = el("tr");
        tr.appendChild(el("td", { className: "mono" }, e.date || "—"));
        const tdNode = el("td");
        tdNode.appendChild(buildNodeChip(e.node_id || ""));
        tr.appendChild(tdNode);
        tr.appendChild(el("td", null, errorTypeLabel(e.type)));
        tr.appendChild(el("td", { className: "mono" }, e.cbm_confidence ? "C=" + e.cbm_confidence : "—"));
        tr.appendChild(el("td", null, e.what_happened || e.root_cause || "—"));
        const statusText = e.resolved
          ? t("errorsTab.resolved")
          : (e.hypercorrection_due ? t("errorsTab.reviewPrefix", { date: e.hypercorrection_due }) : t("errorsTab.open"));
        tr.appendChild(el("td", null, statusText));
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      panel.appendChild(wrap);
      return panel;
    }

    if (!goal.format_constraints.length) {
      panel.appendChild(el("p", { className: "muted" }, t("constraintsTab.empty")));
      return panel;
    }
    const ul = el("ul", { className: "plain-list" });
    goal.format_constraints.forEach(function (c) { ul.appendChild(el("li", null, c)); });
    panel.appendChild(ul);
    return panel;
  }

  function render() {
    syncDesktopRootAttr();
    syncDocumentPrefs();
    const app = document.getElementById("app");
    app.textContent = "";
    if (isFramelessRuntime()) {
      app.appendChild(buildResizeHandles());
      app.appendChild(buildTitlebar());
    }

    const shell = el("div", { className: "shell" });
    const goal = getActiveGoal();
    shell.appendChild(buildSidebar(goal));

    const main = el("main", { className: "main" });
    if (!goal) {
      const box = el("div", { className: "panel empty-state" });
      const head = el("div", { className: "empty-header" });
      head.appendChild(el("h2", null, t("emptyState.title")));
      head.appendChild(buildHeaderActions());
      box.appendChild(head);
      box.appendChild(el("p", { className: "muted" }, t("emptyState.body")));
      box.appendChild(el("code", { className: "mono" }, t("emptyState.promptExample")));
      const tip = el("p", { className: "empty-tip" });
      tip.appendChild(document.createTextNode(t("emptyState.demoTip")));
      tip.appendChild(el("code", { className: "mono" }, t("emptyState.demoCmd")));
      box.appendChild(tip);
      if (payload.profile_missing) {
        box.appendChild(el("p", { className: "muted mono" }, t("emptyState.profileMissingNote")));
      }
      main.appendChild(box);
      shell.appendChild(main);
      app.appendChild(shell);
      return;
    }

    main.appendChild(buildHeader(goal));
    const ws = el("div", { className: "workspace-grid" });
    ws.appendChild(buildGraphPanel(goal));
    ws.appendChild(buildInspector(goal, false));
    main.appendChild(ws);
    main.appendChild(buildBottomTabs(goal));
    shell.appendChild(main);
    app.appendChild(shell);
  }

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "F5" || ((ev.ctrlKey || ev.metaKey) && ev.code === "KeyR")) {
      ev.preventDefault();
      triggerRefresh({ manual: true });
      return;
    }
    if (isEditableTarget(ev.target) || ev.ctrlKey || ev.metaKey || ev.altKey) {
      return;
    }
    if (ev.key === "Escape" && state.selectedNodeId) {
      ev.preventDefault();
      const activeGoal = getActiveGoal();
      if (activeGoal) {
        applySelectionInPlace(activeGoal, null, false);
      }
      return;
    }
    if (ev.code === "KeyR") {
      ev.preventDefault();
      triggerRefresh({ manual: true });
      return;
    }
    if (state.activeTab === "cards" && getDesktopApi()) {
      const goal = getActiveGoal();
      if (!goal) return;
      const session = ensureCardSession(goal);
      const card = getCurrentSessionCard(goal);
      if (!card || !session) return;
      if (ev.code === "KeyF" && !cardBusy) {
        ev.preventDefault();
        flagCurrentCard();
      } else if (!session.revealed && (ev.code === "Space" || ev.key === "Enter")) {
        if (ev.target && String(ev.target.tagName || "").toUpperCase() === "BUTTON") return;
        ev.preventDefault();
        revealCurrentCard();
      } else if (session.revealed && ev.key >= "1" && ev.key <= "4" && !cardBusy) {
        ev.preventDefault();
        submitCardReview(Number(ev.key));
      }
    }
  });

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      pollStateStamp();
    }
  });

  window.addEventListener("pywebviewready", function () {
    syncDesktopRootAttr();
    if (!lastSyncLabel) {
      lastSyncLabel = formatClockNow();
    }
    startAutoPolling();
    renderPreservingFocus();
  });

  syncDesktopRootAttr();
  syncDocumentPrefs();
  if (getDesktopApi()) {
    lastSyncLabel = formatClockNow();
    startAutoPolling();
  }

  render();
})();
</script>
</body>
</html>
"""


def render_dashboard_html(payload: dict[str, Any]) -> str:
    """Inject escaped JSON payload into the self-contained HTML template."""
    return _HTML_TEMPLATE.replace("__PAYLOAD_JSON__", serialize_json_for_html(payload))
