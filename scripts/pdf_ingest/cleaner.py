"""Text normalization and header/footer/watermark cleanup for PDF pages."""

from __future__ import annotations

import re
from collections import Counter

from .config import MIN_TEXT_CHARS_PER_PAGE, SCAN_WARNING_RATIO, CleanupConfig

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_SOFT_BREAK_RE = re.compile(r"([А-Яа-яЁёA-Za-z])[\u00ad\ufffd]\s*([А-Яа-яЁёA-Za-z])")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"\s+")
_EDGE_MARKDOWN_RE = re.compile(r"^[\s*_`#]+|[\s*_`#]+$")

_HEADER_SCAN_COUNT = 2
_FOOTER_SCAN_COUNT = 2
_PAGE_NUMBER_TOLERANCE = 3


def normalize_text(raw_text: str) -> str:
    """Normalize line endings, remove control bytes, and repair soft word breaks."""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_CHARS_RE.sub("", text)
    # PyMuPDF sometimes emits soft hyphens or U+FFFD where PDF text hyphenates lines.
    return _SOFT_BREAK_RE.sub(r"\1\2", text)


def _normalize_margin_key(line: str) -> str:
    stripped = _EDGE_MARKDOWN_RE.sub("", line).strip()
    return _MULTI_SPACE_RE.sub(" ", stripped).casefold()


def _non_empty_indices(lines: list[str]) -> list[int]:
    return [idx for idx, line in enumerate(lines) if line.strip()]


def detect_repeating_margin_lines(
    pages_lines: list[list[str]],
    config: CleanupConfig,
) -> set[str]:
    """Identify short header/footer lines repeated across enough pages."""
    if not config.auto_strip_repeating_margins or len(pages_lines) < config.min_repeat_pages:
        return set()

    counts: Counter[str] = Counter()
    for lines in pages_lines:
        indices = _non_empty_indices(lines)
        edge_indices = set(indices[:_HEADER_SCAN_COUNT] + indices[-_FOOTER_SCAN_COUNT:])
        seen_on_page: set[str] = set()
        for idx in edge_indices:
            candidate = lines[idx].strip()
            if len(candidate) > config.max_header_footer_length:
                continue
            key = _normalize_margin_key(candidate)
            if key and not config.bare_page_number_pattern.match(candidate):
                seen_on_page.add(key)
        counts.update(seen_on_page)

    threshold = max(config.min_repeat_pages, int(len(pages_lines) * config.min_repeat_ratio + 0.9999))
    return {key for key, count in counts.items() if count >= threshold}


def _matches_drop_pattern(line: str, config: CleanupConfig) -> bool:
    return any(pattern.match(line) for pattern in config.drop_line_patterns)


def _is_bare_page_number_candidate(
    line: str,
    previous_non_empty: str | None,
    page_number: int,
    config: CleanupConfig,
) -> bool:
    match = config.bare_page_number_pattern.match(line)
    if not match:
        return False
    # Guard against deleting numeric problem answers (e.g. "Ответ\n112" at top of a page).
    if previous_non_empty is not None and config.answer_label_pattern.match(previous_non_empty):
        return False
    parsed_number = int(match.group(1))
    return abs(parsed_number - page_number) <= _PAGE_NUMBER_TOLERANCE


def _is_labeled_page_number(line: str, config: CleanupConfig) -> bool:
    return any(pattern.match(line) for pattern in config.labeled_page_number_patterns)


def _drop_configured_lines(lines: list[str], config: CleanupConfig) -> list[str]:
    kept: list[str] = []
    skip_next_table_separator = False
    for line in lines:
        if skip_next_table_separator:
            skip_next_table_separator = False
            if _TABLE_SEPARATOR_RE.match(line):
                continue
        if _matches_drop_pattern(line, config):
            # When pymupdf4llm parses a running header as a Markdown table, drop its divider row too.
            if "|" in line:
                skip_next_table_separator = True
            continue
        kept.append(line)
    return kept


def _strip_margin_noise(
    lines: list[str],
    page_number: int,
    config: CleanupConfig,
    repeating_margins: set[str],
) -> list[str]:
    indices = _non_empty_indices(lines)
    if not indices:
        return lines

    top_margin = set(indices[:_HEADER_SCAN_COUNT])
    bottom_margin = set(indices[-_FOOTER_SCAN_COUNT:])
    bare_number_positions = set(indices[:1] + indices[-_FOOTER_SCAN_COUNT:])

    drop_indices: set[int] = set()
    for pos, idx in enumerate(indices):
        line = lines[idx]
        if idx in top_margin or idx in bottom_margin:
            if repeating_margins and _normalize_margin_key(line) in repeating_margins:
                drop_indices.add(idx)
                continue
            if _is_labeled_page_number(line, config):
                drop_indices.add(idx)
                continue
        if idx in bare_number_positions:
            previous_line = lines[indices[pos - 1]] if pos > 0 else None
            if _is_bare_page_number_candidate(line, previous_line, page_number, config):
                drop_indices.add(idx)

    return [line for idx, line in enumerate(lines) if idx not in drop_indices]


def clean_page_lines(
    lines: list[str],
    page_number: int,
    config: CleanupConfig,
    repeating_margins: set[str],
) -> list[str]:
    """Remove configured watermarks, repeating headers/footers, and margin page numbers."""
    without_patterns = _drop_configured_lines(lines, config)
    return _strip_margin_noise(without_patterns, page_number, config, repeating_margins)


def clean_pages(raw_pages: list[str], config: CleanupConfig) -> list[str]:
    """Clean extracted Markdown text for all pages of a document."""
    normalized_pages = [normalize_text(page).split("\n") for page in raw_pages]
    # Run pattern drops before auto-detecting repeats so partially varying headers don't mask margins.
    pattern_filtered = [_drop_configured_lines(lines, config) for lines in normalized_pages]
    repeating_margins = detect_repeating_margin_lines(pattern_filtered, config)

    cleaned_pages: list[str] = []
    for page_index, lines in enumerate(pattern_filtered):
        page_number = page_index + 1
        cleaned_lines = _strip_margin_noise(lines, page_number, config, repeating_margins)
        joined = "\n".join(cleaned_lines).strip()
        joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
        cleaned_pages.append(joined)
    return cleaned_pages


def detect_scan_pages(
    cleaned_pages: list[str],
    *,
    min_chars: int = MIN_TEXT_CHARS_PER_PAGE,
    min_ratio: float = SCAN_WARNING_RATIO,
) -> tuple[bool, list[int]]:
    """Detect pages with too little extracted text (likely scanned images without OCR layer)."""
    low_text_pages: list[int] = []
    for page_index, text in enumerate(cleaned_pages):
        non_ws_len = len(_MULTI_SPACE_RE.sub("", text))
        if non_ws_len < min_chars:
            low_text_pages.append(page_index + 1)

    total_pages = len(cleaned_pages)
    if total_pages == 0:
        return False, []
    ratio = len(low_text_pages) / total_pages
    # Avoid false alarms from a single cover/blank page in long documents.
    scan_warning = ratio >= min_ratio and (total_pages < 3 or len(low_text_pages) >= 2)
    return scan_warning, low_text_pages
