"""Tests for scripts/ingest_pdf.py and scripts/pdf_ingest/."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pymupdf

from tests.helpers import ensure_scripts_on_path, run_script

ensure_scripts_on_path()

from pdf_ingest.config import _ensure_within, resolve_paths, sanitize_asset_slug  # noqa: E402


class IngestPdfTests(unittest.TestCase):
    def test_ingest_text_pdf_generates_md_toc_and_safe_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            in_dir = tmp / "in"
            out_dir = tmp / "out"
            in_dir.mkdir()
            pdf_path = in_dir / "sample.pdf"

            doc = pymupdf.open()
            for page_no in (1, 2):
                page = doc.new_page()
                page.insert_text((72, 72), f"Chapter {page_no}: Linear Equations", fontsize=18)
                page.insert_text(
                    (72, 110),
                    (
                        f"Page {page_no} explains how to solve linear equations step by step, "
                        "verify domain constraints, and substitute roots back into the original equation."
                    ),
                    fontsize=11,
                )
            doc.save(str(pdf_path))
            doc.close()

            res = run_script("ingest_pdf.py", [str(pdf_path), "-o", str(out_dir)])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("WARNING: Scan/low-text PDF detected", res.stdout)

            md_path = out_dir / "sample.md"
            toc_path = out_dir / "sample.toc.md"
            self.assertTrue(md_path.is_file())
            self.assertTrue(toc_path.is_file())

            md_text = md_path.read_text(encoding="utf-8")
            toc_text = toc_path.read_text(encoding="utf-8")
            self.assertIn('source_pdf: "sample.pdf"', md_text)
            self.assertNotIn("../", md_text.split("---", 2)[1])
            self.assertNotIn("scan_warning:", md_text)
            self.assertIn("<!-- Page 1 -->", md_text)
            self.assertIn("<!-- Page 2 -->", md_text)
            self.assertIn("<!-- Page 1 -->", toc_text)
            self.assertIn("<!-- Page 2 -->", toc_text)

    def test_ingest_empty_pdf_triggers_scan_warning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pdf_path = tmp / "blank.pdf"
            out_dir = tmp / "out_blank"

            doc = pymupdf.open()
            doc.new_page()
            doc.new_page()
            doc.save(str(pdf_path))
            doc.close()

            res = run_script("ingest_pdf.py", [str(pdf_path), "-o", str(out_dir)])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("WARNING: Scan/low-text PDF detected", res.stdout)

            md_text = (out_dir / "blank.md").read_text(encoding="utf-8")
            self.assertIn("scan_warning: true", md_text)
            self.assertIn("low_text_pages: [1, 2]", md_text)
            self.assertTrue((out_dir / "blank.toc.md").is_file())

    def test_ingest_pdf_path_traversal_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            slug = sanitize_asset_slug("../evil..name/a")
            self.assertNotIn("..", slug)
            self.assertNotIn("/", slug)
            self.assertNotIn("\\", slug)

            with self.assertRaises(ValueError):
                _ensure_within(tmp, tmp / ".." / "escape.md", "Output Markdown path")

            non_pdf = tmp / "notes.txt"
            non_pdf.write_text("hello", encoding="utf-8")
            with self.assertRaises(ValueError):
                resolve_paths(non_pdf, tmp / "out")

            with self.assertRaises(FileNotFoundError):
                resolve_paths(tmp / "missing.pdf", tmp / "out")


if __name__ == "__main__":
    unittest.main()
