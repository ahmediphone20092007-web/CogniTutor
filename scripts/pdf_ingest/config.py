"""Configuration loading and path validation for PDF ingestion."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATTERNS_PATH = Path(__file__).resolve().parent / "default_patterns.json"
VALID_RENDER_MODES = ("auto", "all", "none")
MIN_DPI = 72
MAX_DPI = 400
MIN_TEXT_CHARS_PER_PAGE = 40
SCAN_WARNING_RATIO = 0.30


@dataclass(frozen=True)
class CleanupConfig:
    """Compiled text cleanup rules applied to extracted PDF pages."""

    drop_line_patterns: tuple[re.Pattern[str], ...]
    bare_page_number_pattern: re.Pattern[str]
    labeled_page_number_patterns: tuple[re.Pattern[str], ...]
    answer_label_pattern: re.Pattern[str]
    auto_strip_repeating_margins: bool
    min_repeat_pages: int
    min_repeat_ratio: float
    max_header_footer_length: int


@dataclass(frozen=True)
class IngestConfig:
    """Resolved runtime options for converting a single PDF."""

    pdf_path: Path
    output_md_path: Path
    assets_dir: Path
    assets_rel_prefix: str
    cleanup: CleanupConfig
    dpi: int
    render_pages: str
    extract_figures: bool
    output_toc_path: Path | None = None

    @property
    def toc_path(self) -> Path:
        """Return the output path for the companion table-of-contents file."""
        if self.output_toc_path is not None:
            return self.output_toc_path
        return resolve_toc_path(self.output_md_path)


def _compile_regex(pattern: str, field_name: str) -> re.Pattern[str]:
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError(f"Pattern in '{field_name}' must be a non-empty string.")
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid regex in '{field_name}': {pattern!r} ({exc})") from exc


def _require_string_list(data: dict[str, object], key: str) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"Field '{key}' in patterns config must be a list of strings.")
    return list(value)


def load_cleanup_config(
    patterns_path: Path | None = None,
    extra_patterns: list[str] | None = None,
    disable_auto_headers: bool = False,
) -> CleanupConfig:
    """Load and validate cleanup rules from JSON, plus optional CLI regexes."""
    config_file = patterns_path if patterns_path is not None else DEFAULT_PATTERNS_PATH
    if not config_file.is_file():
        raise FileNotFoundError(f"Patterns config not found: {config_file}")

    try:
        raw_data = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to read patterns config '{config_file}': {exc}") from exc

    if not isinstance(raw_data, dict):
        raise ValueError(f"Patterns config '{config_file}' must contain a JSON object.")

    drop_strings = _require_string_list(raw_data, "drop_line_patterns")
    if extra_patterns:
        drop_strings.extend(extra_patterns)

    labeled_strings = _require_string_list(raw_data, "labeled_page_number_patterns")
    bare_raw = raw_data.get("bare_page_number_pattern")
    answer_raw = raw_data.get("answer_label_pattern")
    if not isinstance(bare_raw, str) or not isinstance(answer_raw, str):
        raise ValueError(
            "Fields 'bare_page_number_pattern' and 'answer_label_pattern' must be strings."
        )

    auto_strip = bool(raw_data.get("auto_strip_repeating_margins", True))
    if disable_auto_headers:
        auto_strip = False

    min_repeat_pages = raw_data.get("min_repeat_pages", 3)
    min_repeat_ratio = raw_data.get("min_repeat_ratio", 0.4)
    max_length = raw_data.get("max_header_footer_length", 120)

    if not isinstance(min_repeat_pages, int) or min_repeat_pages < 2:
        raise ValueError("Field 'min_repeat_pages' must be an integer >= 2.")
    if not isinstance(min_repeat_ratio, (int, float)) or not (0.0 < min_repeat_ratio <= 1.0):
        raise ValueError("Field 'min_repeat_ratio' must be a number in (0, 1].")
    if not isinstance(max_length, int) or max_length < 1:
        raise ValueError("Field 'max_header_footer_length' must be a positive integer.")

    return CleanupConfig(
        drop_line_patterns=tuple(
            _compile_regex(pattern, "drop_line_patterns") for pattern in drop_strings
        ),
        bare_page_number_pattern=_compile_regex(bare_raw, "bare_page_number_pattern"),
        labeled_page_number_patterns=tuple(
            _compile_regex(pattern, "labeled_page_number_patterns")
            for pattern in labeled_strings
        ),
        answer_label_pattern=_compile_regex(answer_raw, "answer_label_pattern"),
        auto_strip_repeating_margins=auto_strip,
        min_repeat_pages=min_repeat_pages,
        min_repeat_ratio=float(min_repeat_ratio),
        max_header_footer_length=max_length,
    )


def sanitize_asset_slug(stem: str) -> str:
    """Build a safe single-segment directory name for extracted PDF assets."""
    cleaned = re.sub(r"[^\w.-]+", "_", stem, flags=re.UNICODE).strip("._- ")
    # Collapse consecutive dots to prevent path traversal tokens like "..".
    cleaned = re.sub(r"\.{2,}", "_", cleaned)
    return cleaned or "document"


def _ensure_within(base_dir: Path, target_path: Path, label: str) -> Path:
    base_resolved = base_dir.resolve()
    try:
        rel_parts = target_path.relative_to(base_dir).parts
    except ValueError as exc:
        raise ValueError(f"{label} escapes target directory {base_resolved}: {target_path}") from exc
    current = base_dir
    for part in rel_parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"{label} contains a symlink and is refused: {current}")
    resolved_target = target_path.resolve()
    try:
        resolved_target.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(f"{label} escapes target directory {base_resolved}: {resolved_target}") from exc
    return resolved_target


def resolve_toc_path(output_md_path: Path) -> Path:
    """Build and validate <stem>.toc.md next to the output Markdown file."""
    return _ensure_within(
        output_md_path.parent,
        output_md_path.parent / f"{output_md_path.stem}.toc.md",
        "Output TOC path",
    )


def resolve_paths(pdf_path: Path, output_dir: Path | None) -> tuple[Path, Path, Path, str]:
    """Validate input/output paths and compute target Markdown and asset locations."""
    resolved_pdf = pdf_path.expanduser().resolve()
    if not resolved_pdf.exists():
        raise FileNotFoundError(f"PDF file not found: {resolved_pdf}")
    if not resolved_pdf.is_file():
        raise ValueError(f"Input path is not a file: {resolved_pdf}")
    if resolved_pdf.suffix.lower() != ".pdf":
        raise ValueError(f"Input file must have .pdf extension: {resolved_pdf}")

    if output_dir is not None:
        target_dir = output_dir.expanduser().resolve()
        if target_dir.exists() and not target_dir.is_dir():
            raise ValueError(f"Output path is not a directory: {target_dir}")
    else:
        target_dir = resolved_pdf.parent

    slug = sanitize_asset_slug(resolved_pdf.stem)
    output_md_path = _ensure_within(target_dir, target_dir / f"{resolved_pdf.stem}.md", "Output Markdown path")
    assets_dir = _ensure_within(target_dir, target_dir / "assets" / slug, "Assets directory")
    assets_rel_prefix = f"assets/{slug}"
    return resolved_pdf, output_md_path, assets_dir, assets_rel_prefix
