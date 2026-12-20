#!/usr/bin/env python3
"""CLI tool to convert a PDF into cleaned Markdown with page markers and visual assets."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pymupdf
import pymupdf4llm

from pdf_ingest.assets import PageAsset, clear_stale_assets, extract_page_assets, find_watermark_xrefs
from pdf_ingest.cleaner import clean_pages, detect_scan_pages
from pdf_ingest.config import (
    MAX_DPI,
    MIN_DPI,
    VALID_RENDER_MODES,
    IngestConfig,
    load_cleanup_config,
    resolve_paths,
    resolve_toc_path,
)
from pdf_ingest.markdown_io import (
    build_frontmatter,
    build_markdown_document,
    build_toc_markdown,
    write_markdown_file,
)

logger = logging.getLogger("ingest_pdf")


def _configure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a PDF into clean Markdown with <!-- Page N --> markers and PNG assets.",
    )
    parser.add_argument("pdf_path", type=Path, help="Path to the input PDF file (read-only).")
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=None,
        help="Optional directory for the output .md and assets/ folder (default: next to PDF).",
    )
    parser.add_argument(
        "--patterns",
        type=Path,
        default=None,
        help="Optional JSON file overriding default watermark/header cleanup patterns.",
    )
    parser.add_argument(
        "--drop-pattern",
        action="append",
        default=[],
        metavar="REGEX",
        help="Additional regex pattern for lines to strip (repeatable).",
    )
    parser.add_argument(
        "--no-auto-headers",
        action="store_true",
        help="Disable automatic removal of repeating header/footer margin lines.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=180,
        help=f"DPI for rendered vector figures ({MIN_DPI}-{MAX_DPI}, default: 180).",
    )
    parser.add_argument(
        "--render-pages",
        choices=VALID_RENDER_MODES,
        default="auto",
        help="Full-page PNG rendering mode for complex/degraded formulas (default: auto).",
    )
    parser.add_argument(
        "--no-figures",
        action="store_true",
        help="Skip cropping/rendering vector drawings and coordinate grids.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def _format_source_pdf_ref(pdf_path: Path, output_md_path: Path) -> str:
    try:
        return pdf_path.resolve().relative_to(output_md_path.parent.resolve()).as_posix()
    except ValueError:
        # Avoid writing '../' host-path segments when output_dir is outside pdf_path's folder.
        return pdf_path.name


def _extract_raw_page_texts(doc: pymupdf.Document) -> list[str]:
    # Ignore images/graphics during text extraction so full-page watermarks and vector grids
    # don't hide body text or generate noisy fake tables; assets are extracted separately.
    chunks = pymupdf4llm.to_markdown(
        doc,
        page_chunks=True,
        write_images=False,
        ignore_images=True,
        ignore_graphics=True,
        detect_bg_color=False,
    )
    if not isinstance(chunks, list):
        raise RuntimeError("Unexpected output from pymupdf4llm.to_markdown(page_chunks=True).")
    return [str(chunk.get("text", "")) for chunk in chunks]


def convert_pdf(config: IngestConfig) -> dict[str, Any]:
    """Run the PDF-to-Markdown conversion pipeline and return summary counts."""
    clear_stale_assets(config.assets_dir)

    with pymupdf.open(config.pdf_path) as doc:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError(f"PDF has no pages: {config.pdf_path}")

        watermark_xrefs = find_watermark_xrefs(doc)
        if watermark_xrefs:
            logger.debug("Skipping %d repeating watermark image xref(s).", len(watermark_xrefs))

        raw_pages = _extract_raw_page_texts(doc)
        if len(raw_pages) != page_count:
            logger.warning(
                "Extracted %d text chunks for %d PDF pages.", len(raw_pages), page_count
            )

        seen_xrefs: set[int] = set()
        pages_assets: list[list[PageAsset]] = []
        for page_index, page in enumerate(doc):
            page_number = page_index + 1
            raw_text = raw_pages[page_index] if page_index < len(raw_pages) else ""
            # Combine markdown chunk with raw PyMuPDF text so formula artifacts aren't hidden.
            combined_text = f"{raw_text}\n{page.get_text('text')}"
            assets = extract_page_assets(
                doc=doc,
                page=page,
                page_number=page_number,
                raw_page_text=combined_text,
                watermark_xrefs=watermark_xrefs,
                seen_xrefs=seen_xrefs,
                config=config,
            )
            pages_assets.append(assets)

    cleaned_pages = clean_pages(raw_pages, config.cleanup)
    if len(cleaned_pages) < page_count:
        cleaned_pages.extend([""] * (page_count - len(cleaned_pages)))
    scan_warning, low_text_pages = detect_scan_pages(cleaned_pages)
    has_assets = any(pages_assets)
    frontmatter = build_frontmatter(
        source_pdf=_format_source_pdf_ref(config.pdf_path, config.output_md_path),
        page_count=page_count,
        converted_date=date.today().isoformat(),
        assets_rel_dir=config.assets_rel_prefix if has_assets else None,
        scan_warning=scan_warning,
        low_text_pages=low_text_pages,
    )
    markdown = build_markdown_document(frontmatter, cleaned_pages, pages_assets)
    write_markdown_file(config.output_md_path, markdown)
    toc_markdown, toc_entries = build_toc_markdown(markdown, config.output_md_path.name)
    write_markdown_file(config.toc_path, toc_markdown)

    counts: dict[str, Any] = {
        "pages": page_count,
        "images": 0,
        "figures": 0,
        "page_renders": 0,
        "toc_entries": toc_entries,
        "scan_warning": scan_warning,
        "low_text_pages": low_text_pages,
    }
    for assets in pages_assets:
        for asset in assets:
            if asset.kind == "image":
                counts["images"] += 1
            elif asset.kind == "figure":
                counts["figures"] += 1
            elif asset.kind == "page":
                counts["page_renders"] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_streams()
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if not (MIN_DPI <= args.dpi <= MAX_DPI):
        logger.error("Invalid --dpi %d: expected value between %d and %d.", args.dpi, MIN_DPI, MAX_DPI)
        return 2

    try:
        cleanup_config = load_cleanup_config(
            patterns_path=args.patterns,
            extra_patterns=args.drop_pattern,
            disable_auto_headers=args.no_auto_headers,
        )
        pdf_path, output_md_path, assets_dir, assets_rel_prefix = resolve_paths(
            pdf_path=args.pdf_path,
            output_dir=args.output_dir,
        )
        config = IngestConfig(
            pdf_path=pdf_path,
            output_md_path=output_md_path,
            assets_dir=assets_dir,
            assets_rel_prefix=assets_rel_prefix,
            cleanup=cleanup_config,
            dpi=args.dpi,
            render_pages=args.render_pages,
            extract_figures=not args.no_figures,
            output_toc_path=resolve_toc_path(output_md_path),
        )
        counts = convert_pdf(config)
    except (FileNotFoundError, ValueError, RuntimeError, OSError, pymupdf.FileDataError) as exc:
        logger.error("%s", exc)
        return 1

    print(
        f"Converted {counts['pages']} page(s) -> {config.output_md_path}\n"
        f"TOC: {counts['toc_entries']} entr(y/ies) -> {config.toc_path}\n"
        f"Assets: {counts['images']} image(s), {counts['figures']} figure(s), "
        f"{counts['page_renders']} full-page render(s)"
        + (f" -> {config.assets_dir}" if (counts["images"] + counts["figures"] + counts["page_renders"]) else "")
    )
    if counts["scan_warning"]:
        pages_csv = ", ".join(str(p) for p in counts["low_text_pages"])
        print(
            f"WARNING: Scan/low-text PDF detected — {len(counts['low_text_pages'])}/{counts['pages']} "
            f"page(s) have little or no extractable text (pages: {pages_csv}). "
            "OCR may be required; do not infer missing content."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
