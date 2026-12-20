"""Extraction of unique images, vector diagrams, and fallback page renders."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from .config import IngestConfig

logger = logging.getLogger(__name__)

_MIN_IMAGE_WIDTH_PX = 48
_MIN_IMAGE_HEIGHT_PX = 48
_WATERMARK_MIN_PAGES = 3
_WATERMARK_MIN_RATIO = 0.30

_HEADER_MARGIN_RATIO = 0.10
_FOOTER_MARGIN_RATIO = 0.09
_CLUSTER_HEADER_CUTOFF = 0.09
_CLUSTER_FOOTER_CUTOFF = 0.92
_MIN_FIGURE_WIDTH_PT = 60.0
_MIN_FIGURE_HEIGHT_PT = 40.0
_MIN_FIGURE_PRIMITIVES = 3
_MERGE_GAP_PT = 22.0
_FIGURE_PAD_X_PT = 24.0
_FIGURE_PAD_Y_PT = 12.0
_MAX_FULL_PAGE_DPI = 150

_CM_ROOT_LINE_RE = re.compile(r"^\s*[psr]\s*$")
# Exclude standalone numbers and section numbers (e.g. "4.1") so TOC pages skip fallback renders.
_SHORT_MATH_LINE_RE = re.compile(r"^\s*(?!\d+(?:\.\d+)*$)[^\s#*\-]{1,3}\s*$")
_MATH_ARTIFACT_TOKENS = ("\x0c", "\ufffd", "−−→", "−→")
_MIN_SHORT_MATH_LINES = 6


@dataclass(frozen=True)
class PageAsset:
    """Metadata for a saved PNG asset referenced from Markdown."""

    rel_path: str
    alt_text: str
    kind: str


def clear_stale_assets(assets_dir: Path) -> None:
    """Remove previously generated PNGs only inside this document's asset folder."""
    if assets_dir.is_symlink():
        raise ValueError(f"Refusing to clear symlinked assets directory: {assets_dir}")
    if not assets_dir.is_dir():
        return
    for png_file in assets_dir.glob("*.png"):
        if png_file.is_file() and not png_file.is_symlink():
            png_file.unlink()


def _save_pixmap(pixmap: pymupdf.Pixmap, target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(target_path))


def find_watermark_xrefs(doc: pymupdf.Document) -> set[int]:
    """Find image xrefs repeated across many pages (background logos/watermarks)."""
    page_count = len(doc)
    if page_count < _WATERMARK_MIN_PAGES:
        return set()

    xref_page_counts: dict[int, int] = {}
    for page in doc:
        page_xrefs = {image_info[0] for image_info in page.get_images(full=True)}
        for xref in page_xrefs:
            xref_page_counts[xref] = xref_page_counts.get(xref, 0) + 1

    threshold = max(_WATERMARK_MIN_PAGES, int(page_count * _WATERMARK_MIN_RATIO + 0.9999))
    return {xref for xref, count in xref_page_counts.items() if count >= threshold}


def _to_png_compatible_pixmap(doc: pymupdf.Document, xref: int) -> pymupdf.Pixmap | None:
    pixmap = pymupdf.Pixmap(doc, xref)
    if pixmap.colorspace is None:
        return None
    if pixmap.colorspace.n > 3:
        # PNG does not support CMYK or DeviceN color spaces directly.
        return pymupdf.Pixmap(pymupdf.csRGB, pixmap)
    return pixmap


def extract_embedded_images(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    page_number: int,
    watermark_xrefs: set[int],
    seen_xrefs: set[int],
    assets_dir: Path,
    rel_prefix: str,
) -> list[PageAsset]:
    """Save unique non-watermark embedded raster images from a PDF page."""
    assets: list[PageAsset] = []
    image_index = 0
    for image_info in page.get_images(full=True):
        xref = image_info[0]
        if xref in watermark_xrefs or xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)

        try:
            pixmap = _to_png_compatible_pixmap(doc, xref)
        except (RuntimeError, ValueError) as exc:
            logger.warning("Skipping image xref=%d on page %d: %s", xref, page_number, exc)
            continue

        if pixmap is None or pixmap.width < _MIN_IMAGE_WIDTH_PX or pixmap.height < _MIN_IMAGE_HEIGHT_PX:
            continue

        image_index += 1
        filename = f"p{page_number:02d}_img{image_index}.png"
        _save_pixmap(pixmap, assets_dir / filename)
        assets.append(
            PageAsset(
                rel_path=f"{rel_prefix}/{filename}",
                alt_text=f"Стр. {page_number} — изображение {image_index}",
                kind="image",
            )
        )
    return assets


def _is_margin_divider_rule(rect: pymupdf.Rect, page_rect: pymupdf.Rect) -> bool:
    page_height = page_rect.height
    is_thin_horizontal = rect.height <= 4.0 and rect.width >= 0.4 * page_rect.width
    in_header = rect.y1 <= _HEADER_MARGIN_RATIO * page_height
    in_footer = rect.y0 >= (1.0 - _FOOTER_MARGIN_RATIO) * page_height
    return is_thin_horizontal and (in_header or in_footer)


def _is_full_page_background(rect: pymupdf.Rect, page_rect: pymupdf.Rect) -> bool:
    return rect.width >= 0.92 * page_rect.width and rect.height >= 0.92 * page_rect.height


def _expanded_rects_intersect(first: pymupdf.Rect, second: pymupdf.Rect, gap: float) -> bool:
    expanded = pymupdf.Rect(first.x0 - gap, first.y0 - gap, first.x1 + gap, first.y1 + gap)
    return expanded.intersects(second)


def _merge_nearby_rects(rects: list[pymupdf.Rect], gap: float) -> list[pymupdf.Rect]:
    merged = list(rects)
    changed = True
    while changed:
        changed = False
        result: list[pymupdf.Rect] = []
        while merged:
            current = merged.pop(0)
            index = 0
            while index < len(merged):
                if _expanded_rects_intersect(current, merged[index], gap):
                    current |= merged.pop(index)
                    changed = True
                else:
                    index += 1
            result.append(current)
        merged = result
    return merged


def _count_overlapping_drawings(cluster: pymupdf.Rect, drawings: list[dict[str, object]]) -> int:
    count = 0
    for drawing in drawings:
        rect_obj = drawing.get("rect")
        if rect_obj is None:
            continue
        if pymupdf.Rect(rect_obj).intersects(cluster):
            count += 1
    return count


def extract_vector_figures(
    page: pymupdf.Page,
    page_number: int,
    assets_dir: Path,
    rel_prefix: str,
    dpi: int,
) -> list[PageAsset]:
    """Cluster and render vector drawings (TikZ graphs, coordinate grids, diagrams)."""
    page_rect = page.rect
    page_height = page_rect.height

    body_drawings: list[dict[str, object]] = []
    for drawing in page.get_drawings():
        rect_obj = drawing.get("rect")
        if rect_obj is None:
            continue
        rect = pymupdf.Rect(rect_obj)
        if rect.is_empty or rect.is_infinite:
            continue
        if _is_margin_divider_rule(rect, page_rect) or _is_full_page_background(rect, page_rect):
            continue
        body_drawings.append(drawing)

    if not body_drawings:
        return []

    raw_clusters = page.cluster_drawings(
        drawings=body_drawings,
        x_tolerance=6,
        y_tolerance=6,
        final_filter=True,
    )

    candidate_rects: list[pymupdf.Rect] = []
    for cluster in raw_clusters:
        rect = pymupdf.Rect(cluster)
        purely_in_header = rect.y1 <= _CLUSTER_HEADER_CUTOFF * page_height
        purely_in_footer = rect.y0 >= _CLUSTER_FOOTER_CUTOFF * page_height
        if purely_in_header or purely_in_footer:
            continue
        if rect.width < _MIN_FIGURE_WIDTH_PT or rect.height < _MIN_FIGURE_HEIGHT_PT:
            continue
        if _count_overlapping_drawings(rect, body_drawings) < _MIN_FIGURE_PRIMITIVES:
            continue
        candidate_rects.append(rect)

    # Merge adjacent clusters so multi-part diagrams (axes + arrows + ticks) stay in one image.
    merged_rects = _merge_nearby_rects(candidate_rects, _MERGE_GAP_PT)
    merged_rects.sort(key=lambda rect: (round(rect.y0, 1), round(rect.x0, 1)))

    assets: list[PageAsset] = []
    for figure_index, rect in enumerate(merged_rects, start=1):
        # Generous padding keeps TikZ labels (A, B, C, x, y, vector names) from clipping.
        padded = pymupdf.Rect(
            max(page_rect.x0, rect.x0 - _FIGURE_PAD_X_PT),
            max(page_rect.y0, rect.y0 - _FIGURE_PAD_Y_PT),
            min(page_rect.x1, rect.x1 + _FIGURE_PAD_X_PT),
            min(page_rect.y1, rect.y1 + _FIGURE_PAD_Y_PT),
        )
        pixmap = page.get_pixmap(clip=padded, dpi=dpi)
        filename = f"p{page_number:02d}_fig{figure_index}.png"
        _save_pixmap(pixmap, assets_dir / filename)
        assets.append(
            PageAsset(
                rel_path=f"{rel_prefix}/{filename}",
                alt_text=f"Стр. {page_number} — рисунок {figure_index}",
                kind="figure",
            )
        )
    return assets


def needs_full_page_render(raw_page_text: str) -> bool:
    """Detect degraded math extraction where a full-page image helps verify formulas."""
    if any(token in raw_page_text for token in _MATH_ARTIFACT_TOKENS):
        return True

    short_math_lines = 0
    for line in raw_page_text.splitlines():
        if _CM_ROOT_LINE_RE.match(line):
            return True
        if _SHORT_MATH_LINE_RE.match(line):
            short_math_lines += 1
            if short_math_lines >= _MIN_SHORT_MATH_LINES:
                return True
    return False


def _render_full_page(
    page: pymupdf.Page,
    page_number: int,
    assets_dir: Path,
    rel_prefix: str,
    dpi: int,
) -> PageAsset:
    render_dpi = min(dpi, _MAX_FULL_PAGE_DPI)
    pixmap = page.get_pixmap(dpi=render_dpi)
    filename = f"p{page_number:02d}_page.png"
    _save_pixmap(pixmap, assets_dir / filename)
    return PageAsset(
        rel_path=f"{rel_prefix}/{filename}",
        alt_text=f"Стр. {page_number} — снимок страницы",
        kind="page",
    )


def extract_page_assets(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    page_number: int,
    raw_page_text: str,
    watermark_xrefs: set[int],
    seen_xrefs: set[int],
    config: IngestConfig,
) -> list[PageAsset]:
    """Extract all configured visual assets (images, vector figures, page renders)."""
    page_assets: list[PageAsset] = []
    page_assets.extend(
        extract_embedded_images(
            doc=doc,
            page=page,
            page_number=page_number,
            watermark_xrefs=watermark_xrefs,
            seen_xrefs=seen_xrefs,
            assets_dir=config.assets_dir,
            rel_prefix=config.assets_rel_prefix,
        )
    )
    if config.extract_figures:
        page_assets.extend(
            extract_vector_figures(
                page=page,
                page_number=page_number,
                assets_dir=config.assets_dir,
                rel_prefix=config.assets_rel_prefix,
                dpi=config.dpi,
            )
        )

    should_render_page = config.render_pages == "all" or (
        config.render_pages == "auto" and needs_full_page_render(raw_page_text)
    )
    if should_render_page:
        page_assets.append(
            _render_full_page(
                page=page,
                page_number=page_number,
                assets_dir=config.assets_dir,
                rel_prefix=config.assets_rel_prefix,
                dpi=config.dpi,
            )
        )
    return page_assets
