"""Markdown assembly with YAML frontmatter and page markers."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .assets import PageAsset

_PAGE_MARKER_PATTERN = re.compile(r"^<!--\s*Page\s+(\d+)\s*-->$")
_HEADING_PATTERN = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")
_FENCE_PATTERN = re.compile(r"^(`{3,}|~{3,})")


def _yaml_quote(value: str) -> str:
    # JSON double-quoting is valid YAML for single-line strings and handles Cyrillic/escapes.
    return json.dumps(value, ensure_ascii=False)


def build_frontmatter(
    source_pdf: str,
    page_count: int,
    converted_date: str,
    assets_rel_dir: str | None,
    *,
    scan_warning: bool = False,
    low_text_pages: list[int] | None = None,
) -> str:
    """Build concise YAML frontmatter describing the converted PDF."""
    lines = [
        "---",
        f"source_pdf: {_yaml_quote(source_pdf)}",
        f"pages: {page_count}",
        f"converted_at: {_yaml_quote(converted_date)}",
    ]
    if assets_rel_dir is not None:
        lines.append(f"assets_dir: {_yaml_quote(assets_rel_dir)}")
    if scan_warning:
        lines.append("scan_warning: true")
        lines.append(f"low_text_pages: {json.dumps(low_text_pages or [])}")
    lines.append("---")
    return "\n".join(lines)


def build_markdown_document(
    frontmatter: str,
    pages_text: list[str],
    pages_assets: list[list[PageAsset]],
) -> str:
    """Combine YAML frontmatter, page markers, cleaned text, and asset links."""
    sections: list[str] = [frontmatter]
    for page_index, (page_text, assets) in enumerate(zip(pages_text, pages_assets)):
        page_number = page_index + 1
        block_parts = [f"<!-- Page {page_number} -->"]
        if page_text:
            block_parts.append(page_text)
        if assets:
            links = "\n\n".join(
                f"![{asset.alt_text}]({asset.rel_path})" for asset in assets
            )
            block_parts.append(links)
        sections.append("\n\n".join(block_parts))
    return "\n\n".join(sections) + "\n"


def build_toc_markdown(markdown_text: str, source_md_name: str) -> tuple[str, int]:
    """Extract page markers and H1-H3 headings with 1-based line ranges into a compact TOC."""
    lines = markdown_text.splitlines()
    total_lines = len(lines)

    start_index = 0
    if lines and lines[0].strip() == "---":
        for idx in range(1, total_lines):
            if lines[idx].strip() == "---":
                start_index = idx + 1
                break

    raw_entries: list[tuple[str, int, str]] = []
    fence_char: str | None = None
    fence_len = 0

    for idx in range(start_index, total_lines):
        stripped = lines[idx].strip()
        fence_match = _FENCE_PATTERN.match(stripped)
        if fence_match:
            marker = fence_match.group(1)
            if fence_char is None:
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                fence_char = None
                fence_len = 0
            continue
        if fence_char is not None:
            continue

        line_no = idx + 1
        page_match = _PAGE_MARKER_PATTERN.match(stripped)
        if page_match:
            raw_entries.append(("page", line_no, f"<!-- Page {page_match.group(1)} -->"))
            continue

        heading_match = _HEADING_PATTERN.match(stripped)
        if heading_match:
            hashes, text = heading_match.group(1), heading_match.group(2).strip()
            raw_entries.append(("heading", line_no, f"{hashes} {text}"))

    page_line_numbers = [line_no for kind, line_no, _label in raw_entries if kind == "page"]
    page_end_by_start: dict[int, int] = {}
    for pos, page_start in enumerate(page_line_numbers):
        page_end_by_start[page_start] = (
            page_line_numbers[pos + 1] - 1 if pos + 1 < len(page_line_numbers) else total_lines
        )

    out_lines = [f"# TOC: {source_md_name} ({total_lines} lines)", ""]
    inside_page = False
    for kind, line_no, label in raw_entries:
        if kind == "page":
            inside_page = True
            end_line = page_end_by_start[line_no]
            out_lines.append(f"- L{line_no}-L{end_line}: {label}")
        else:
            indent = "  " if inside_page else ""
            out_lines.append(f"{indent}- L{line_no}: {label}")

    if not raw_entries:
        out_lines.append("- (no page markers or H1-H3 headings found)")

    return "\n".join(out_lines) + "\n", len(raw_entries)


def write_markdown_file(path: Path, content: str) -> None:
    """Write UTF-8 Markdown output with consistent LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
