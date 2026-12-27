"""Unit tests for modular backend services, security controls, and configuration."""

import unittest

from unittest.mock import patch

from fastapi import HTTPException
import pymupdf

from app.config import Settings
from app.middleware import SlidingWindowRateLimiter
from app.services import document_processor
from app.services.document_processor import (
    chunk_text,
    extract_document_text,
    sanitize_filename,
    validate_upload_bytes,
)
from app.services.rag_service import extract_followups, strip_thinking_blocks
from app.services.vector_store import ChromaVectorStore


class ServicesUnitTestCase(unittest.TestCase):
    def test_validate_pdf_magic_bytes_rejects_spoofed_pdf(self):
        with self.assertRaises(HTTPException) as ctx:
            validate_upload_bytes("fake.pdf", b"This is plain text pretending to be PDF")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("%PDF", ctx.exception.detail)

    def test_validate_pdf_magic_bytes_accepts_valid_header(self):
        clean = validate_upload_bytes("../../report.pdf", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n")
        self.assertEqual(clean, "report.pdf")

    def test_validate_text_rejects_binary_nul_bytes(self):
        with self.assertRaises(HTTPException) as ctx:
            validate_upload_bytes("notes.md", b"hello\x00world")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("binary", ctx.exception.detail.lower())

    def test_extract_document_text_decodes_utf8_with_replacement(self):
        text = extract_document_text("doc.txt", b"Valid \xff\xfe text")
        self.assertIn("Valid", text)
        self.assertIn("text", text)

    def test_pdf_ocr_rejects_over_budget_documents_before_rendering(self):
        with pymupdf.open() as pdf:
            pdf.new_page(width=50, height=50)
            pdf.new_page(width=100, height=100)
            contents = pdf.tobytes()

        for limit, value, detail in (
            ("MAX_OCR_PAGES", 1, "pages"),
            ("MAX_OCR_SIDE_PX", 99, "dimensions"),
            ("MAX_OCR_TOTAL_PIXELS", 12_499, "total pixels"),
        ):
            with (
                self.subTest(limit=limit),
                patch.object(document_processor, limit, value),
                patch.object(pymupdf.Page, "get_pixmap") as render,
                self.assertRaises(HTTPException) as ctx,
            ):
                extract_document_text("scan.pdf", contents)
            self.assertEqual(ctx.exception.status_code, 422)
            self.assertIn(detail, ctx.exception.detail)
            render.assert_not_called()

    def test_pdf_ocr_accepts_rotated_page_at_budget(self):
        with pymupdf.open() as pdf:
            pdf.new_page(width=79.5, height=99.5).set_rotation(90)
            contents = pdf.tobytes()

        def read_image(image):
            self.assertEqual(image.size, (100, 80))
            self.assertEqual(image.mode, "RGB")
            return "Recognized text"

        with (
            patch.object(document_processor, "MAX_OCR_SIDE_PX", 100),
            patch.object(document_processor, "MAX_OCR_TOTAL_PIXELS", 8_000),
            patch.object(document_processor.pytesseract, "image_to_string", side_effect=read_image) as ocr,
        ):
            self.assertEqual(extract_document_text("scan.pdf", contents), "Recognized text")
            ocr.assert_called_once()

    def test_pdf_with_embedded_text_bypasses_ocr_budget(self):
        text = "This paragraph contains enough embedded text to bypass OCR."
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40, 40), text)
            contents = pdf.tobytes()

        with (
            patch.object(document_processor, "MAX_OCR_SIDE_PX", 100),
            patch.object(pymupdf.Page, "get_pixmap") as render,
        ):
            self.assertEqual(extract_document_text("text.pdf", contents), text)
            render.assert_not_called()

    def test_chunk_text_empty_returns_empty(self):
        self.assertEqual(chunk_text("   \n\n  "), [])

    def test_strip_thinking_blocks_and_extract_followups(self):
        raw = (
            "<thinking>Step 1: Verify.</thinking>\n"
            "Revenue grew 25% [Q4.pdf].\n\n"
            "FOLLOW_UPS:\n"
            "- What drove Q4 margin growth?\n"
            "- How did EMEA perform?\n"
        )
        clean, thinking = strip_thinking_blocks(raw)
        self.assertEqual(thinking, "Step 1: Verify.")
        answer, followups = extract_followups(clean)
        self.assertEqual(answer, "Revenue grew 25% [Q4.pdf].")
        self.assertEqual(
            followups,
            ["What drove Q4 margin growth?", "How did EMEA perform?"],
        )

    def test_cors_credentials_disabled_for_wildcard(self):
        base_kwargs = dict(
            gemini_api_key="test",
            embedding_model="models/gemini-embedding-2",
            embedding_dim=768,
            generation_model="gemini-3.8-flash",
            generation_temperature=0.2,
            chunk_size=1800,
            chunk_overlap=300,
            top_k=12,
            max_distance=0.78,
            max_upload_mb=20,
            max_query_chars=10000,
            max_history_items=100,
            max_retries=4,
            chroma_api_key="",
            chroma_tenant="",
            chroma_database="",
            chroma_path="./chroma_db",
            rate_limit_enabled=True,
            rate_limit_requests=60,
            rate_limit_window_seconds=60,
        )
        wildcard = Settings(**base_kwargs, allowed_origins=("*",))
        explicit = Settings(**base_kwargs, allowed_origins=("https://rag-app-three-tau.vercel.app",))
        self.assertFalse(wildcard.cors_allow_credentials)
        self.assertTrue(explicit.cors_allow_credentials)

    def test_rate_limiter_enforces_limit_and_resets(self):
        limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60, enabled=True)
        limiter.check("10.0.0.1")
        limiter.check("10.0.0.1")
        with self.assertRaises(HTTPException) as ctx:
            limiter.check("10.0.0.1")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("Retry-After", ctx.exception.headers)
        limiter.reset()
        limiter.check("10.0.0.1")

    def test_sanitize_filename_strips_traversal(self):
        self.assertEqual(sanitize_filename("../secret/../../notes?.md"), "notes_.md")

    def test_chroma_cloud_failure_falls_back_to_local_store(self):
        cfg = Settings(
            gemini_api_key="test",
            embedding_model="models/gemini-embedding-2",
            embedding_dim=768,
            generation_model="gemini-3.8-flash",
            generation_temperature=0.2,
            chunk_size=1800,
            chunk_overlap=300,
            top_k=12,
            max_distance=0.78,
            max_upload_mb=20,
            max_query_chars=10000,
            max_history_items=100,
            max_retries=4,
            chroma_api_key="bad-cloud-key",
            chroma_tenant="tenant",
            chroma_database="db",
            chroma_path="./chroma_db",
            allowed_origins=("*",),
            rate_limit_enabled=True,
            rate_limit_requests=60,
            rate_limit_window_seconds=60,
        )
        with patch("app.services.vector_store.chromadb.CloudClient", side_effect=RuntimeError("Permission denied")):
            store = ChromaVectorStore(cfg)
        self.assertTrue(store.ping())


if __name__ == "__main__":
    unittest.main()
