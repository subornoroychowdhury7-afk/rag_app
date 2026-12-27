"""API contract and mocked end-to-end integration tests for DocQ&A."""

import base64
from dataclasses import replace
import hmac
import json
import secrets
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import (
    GENERATION_MODEL,
    MAX_QUERY_CHARS,
    NO_ANSWER,
    app,
    chunk_text,
    compute_keyword_score,
    llm_client,
    rate_limiter,
    sanitize_filename,
    vector_store,
)
from app.config import settings


TEST_SECRET = secrets.token_hex(32)


def workspace_authorization(**overrides):
    claims = {"typ": "docqa_workspace", "sub": 1, "exp": int(time.time()) + 120}
    claims.update(overrides)
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    signature = base64.urlsafe_b64encode(
        hmac.digest(TEST_SECRET.encode(), payload, "sha256")
    ).rstrip(b"=")
    return f"Bearer {(payload + b'.' + signature).decode()}"


class ApiEndpointsTestCase(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset()
        config = patch("app.auth.settings", replace(settings, docqa_sso_secret=TEST_SECRET))
        config.start()
        self.addCleanup(config.stop)
        self.client = TestClient(app, headers={"Authorization": workspace_authorization()})
        self.addCleanup(self.client.close)

    def tearDown(self):
        rate_limiter.reset()

    def test_health_check_and_security_headers(self):
        with TestClient(app) as anonymous:
            res = anonymous.get("/health", headers={"X-Request-ID": "trace-health-01"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get("status"), "ok")
        self.assertTrue(data.get("vector_store_ready"))
        self.assertIn("gemini_configured", data)
        self.assertEqual(data["generation_model"], GENERATION_MODEL)
        self.assertEqual(res.headers.get("X-Request-ID"), "trace-health-01")
        self.assertIsNotNone(res.headers.get("X-Process-Time-Ms"))
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")

    def test_workspace_routes_require_authentication_before_operations(self):
        routes = [
            ("GET", "/documents", {}),
            ("DELETE", "/documents/sample.txt", {}),
            ("POST", "/documents/sample.txt/summarize", {}),
            ("POST", "/chat", {"json": {"query": "Sample question"}}),
            ("POST", "/upload", {"files": {"file": ("sample.txt", b"sample", "text/plain")}}),
        ]
        with (
            TestClient(app) as anonymous,
            patch("main.vector_store") as store,
            patch("main.rag_service") as rag,
            patch("main.llm_client") as llm,
        ):
            for method, path, kwargs in routes:
                with self.subTest(method=method, path=path):
                    response = anonymous.request(method, path, **kwargs)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
            self.assertFalse(store.mock_calls)
            self.assertFalse(rag.mock_calls)
            self.assertFalse(llm.mock_calls)

    def test_workspace_rejects_invalid_credentials(self):
        valid = workspace_authorization()
        invalid_headers = [
            "Basic not-a-bearer",
            "Bearer malformed",
            valid[:-1] + ("A" if valid[-1] != "A" else "B"),
            workspace_authorization(exp=int(time.time()) - 1),
            workspace_authorization(typ="sso"),
            workspace_authorization(typ="logout"),
            workspace_authorization(sub=0),
        ]
        with patch.object(vector_store, "list_documents") as listing:
            for index, authorization in enumerate(invalid_headers):
                with self.subTest(case=index):
                    response = self.client.get("/documents", headers={"Authorization": authorization})
                    self.assertEqual(response.status_code, 401)
            listing.assert_not_called()

    def test_workspace_denies_requests_when_auth_is_unconfigured(self):
        with (
            patch("app.auth.settings", replace(settings, docqa_sso_secret="")),
            patch.object(vector_store, "list_documents") as listing,
        ):
            self.assertEqual(self.client.get("/documents").status_code, 503)
            listing.assert_not_called()

    def test_workspace_allows_unauthenticated_cors_preflight(self):
        with TestClient(app) as anonymous:
            response = anonymous.options("/documents", headers={
                "Origin": "https://frontend.example",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            })
        self.assertEqual(response.status_code, 200)
        self.assertIn("authorization", response.headers["Access-Control-Allow-Headers"].lower())

    def test_get_documents_format(self):
        res = self.client.get("/documents")
        self.assertEqual(res.status_code, 200)
        self.assertIsInstance(res.json(), list)

    def test_upload_invalid_extension(self):
        res = self.client.post(
            "/upload",
            files={"file": ("malicious.exe", b"binarycontent", "application/octet-stream")},
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("Supported formats", res.json().get("detail", ""))

    def test_upload_spoofed_pdf_rejected(self):
        res = self.client.post(
            "/upload",
            files={"file": ("spoofed.pdf", b"not actually a pdf", "application/pdf")},
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("%PDF", res.json().get("detail", ""))

    def test_upload_empty_file(self):
        res = self.client.post(
            "/upload",
            files={"file": ("empty.txt", b"", "text/plain")},
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("empty", res.json().get("detail", "").lower())

    def test_chat_empty_query_fails(self):
        res = self.client.post("/chat", json={"query": "   "})
        self.assertEqual(res.status_code, 400)

    def test_chat_query_too_long(self):
        long_query = "x" * (MAX_QUERY_CHARS + 5)
        res = self.client.post("/chat", json={"query": long_query})
        self.assertEqual(res.status_code, 400)

    def test_delete_nonexistent_document(self):
        res = self.client.delete("/documents/definitely_nonexistent_doc_12345.pdf")
        self.assertEqual(res.status_code, 404)
        self.assertIn("No document found", res.json().get("detail", ""))

    def test_summarize_nonexistent_document(self):
        res = self.client.post("/documents/definitely_nonexistent_doc_12345.pdf/summarize")
        self.assertEqual(res.status_code, 404)

    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("../../etc/passwd.pdf"), "passwd.pdf")
        self.assertEqual(sanitize_filename("C:\\Users\\test\\doc.txt"), "doc.txt")
        self.assertEqual(sanitize_filename("normal_file.md"), "normal_file.md")

    def test_compute_keyword_score(self):
        query = "What is the SLA for 99.9% uptime?"
        doc_match = "We guarantee a 99.9% uptime SLA under all operating agreements."
        doc_unrelated = "The weather forecast predicts sunny skies and warm temperatures."
        score_match = compute_keyword_score(query, doc_match)
        score_unrelated = compute_keyword_score(query, doc_unrelated)
        self.assertGreater(score_match, 0.7)
        self.assertEqual(score_unrelated, 0.0)

    def test_chunk_text_semantic(self):
        text = "Section 1 discusses algorithms.\n\nSection 2 covers neural network embeddings."
        chunks = chunk_text(text, chunk_size=50, overlap=10)
        self.assertEqual(len(chunks), 2)
        self.assertIn("Section 1", chunks[0])
        self.assertIn("Section 2", chunks[1])

    def test_chat_long_history_allowed(self):
        res = self.client.post(
            "/chat",
            json={
                "query": "What is inside this document?",
                "history": [{"role": "assistant", "content": "x" * 6000}],
            },
        )
        self.assertNotEqual(res.status_code, 400)

    def test_mocked_end_to_end_rag_lifecycle(self):
        test_doc = "__ci_e2e_test_doc.txt"
        sample_body = (
            "DocQ&A Engineering Spec:\n"
            "Service uptime target is 99.95% monthly with P95 retrieval latency under 350ms."
        ).encode("utf-8")

        fake_vec = [0.25] * settings.embedding_dim

        try:
            with (
                patch.object(llm_client, "require_api_key", return_value=None),
                patch.object(llm_client, "embed_texts", return_value=[fake_vec]),
                patch.object(llm_client, "embed_text", return_value=fake_vec),
                patch.object(
                    llm_client,
                    "generate",
                    return_value=(
                        "<thinking>Verified SLA in excerpt.</thinking>\n"
                        "The monthly uptime target is **99.95%** [__ci_e2e_test_doc.txt].\n\n"
                        "FOLLOW_UPS:\n"
                        "- What is the P95 latency target?\n",
                        "gemini-3.8-flash",
                    ),
                ),
            ):
                up = self.client.post(
                    "/upload",
                    files={"file": (test_doc, sample_body, "text/plain")},
                )
                self.assertEqual(up.status_code, 200)
                self.assertEqual(up.json()["filename"], test_doc)

                listing = self.client.get("/documents")
                self.assertEqual(listing.status_code, 200)
                self.assertTrue(any(d["name"] == test_doc for d in listing.json()))

                chat_res = self.client.post(
                    "/chat",
                    json={"query": "What is the uptime target?", "doc_filter": test_doc},
                )
                self.assertEqual(chat_res.status_code, 200)
                body = chat_res.json()
                self.assertIn("99.95%", body["answer"])
                self.assertEqual(body["thinking"], "Verified SLA in excerpt.")
                self.assertEqual(body["source_files"], [test_doc])
                self.assertEqual(len(body["citations"]), 1)
                self.assertEqual(body["suggested_followups"], ["What is the P95 latency target?"])

                summ = self.client.post(f"/documents/{test_doc}/summarize")
                self.assertEqual(summ.status_code, 200)
                self.assertEqual(summ.json()["filename"], test_doc)
                self.assertFalse(summ.json()["truncated"])

                deleted = self.client.delete(f"/documents/{test_doc}")
                self.assertEqual(deleted.status_code, 200)
                self.assertEqual(deleted.json()["chunks_deleted"], 1)
                self.assertTrue(all(d["name"] != test_doc for d in self.client.get("/documents").json()))
        finally:
            vector_store.delete_document(test_doc)

    def test_chat_refuses_when_all_chunks_exceed_distance_cutoff(self):
        with (
            patch.object(llm_client, "require_api_key", return_value=None),
            patch.object(llm_client, "embed_text", return_value=[0.1] * settings.embedding_dim),
            patch.object(vector_store, "count", return_value=1),
            patch.object(
                vector_store,
                "query",
                return_value={
                    "documents": [["Completely unrelated cooking recipe."]],
                    "distances": [[0.95]],
                    "metadatas": [[{"source": "recipe.txt", "chunk_index": 0}]],
                },
            ),
        ):
            res = self.client.post("/chat", json={"query": "Explain quantum chromodynamics"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["answer"], NO_ANSWER)

    def test_chat_overview_query_uses_ordered_chunks(self):
        with (
            patch.object(llm_client, "require_api_key", return_value=None),
            patch.object(vector_store, "count", return_value=2),
            patch.object(
                vector_store,
                "get_ordered_chunks",
                return_value=[
                    "Masterclass Teaching Notability covers audio-synced note taking.",
                    "Split view lets teachers annotate PDFs beside lecture slides.",
                ],
            ),
            patch.object(
                llm_client,
                "generate",
                return_value=(
                    "This PDF is a Masterclass guide on teaching with Notability [Masterclass.pdf].",
                    "gemini-3.5-flash-lite",
                ),
            ),
        ):
            res = self.client.post(
                "/chat",
                json={"query": "what is inside the pdf?", "doc_filter": "Masterclass.pdf"},
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertIn("Masterclass", body["answer"])
            self.assertEqual(body["source_files"], ["Masterclass.pdf"])
            self.assertEqual(len(body["citations"]), 2)

    def test_chat_empty_server_index_reports_index_empty(self):
        with (
            patch.object(llm_client, "require_api_key", return_value=None),
            patch.object(vector_store, "count", return_value=0),
        ):
            res = self.client.post("/chat", json={"query": "what is in the document?"})
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body.get("index_empty"))
            self.assertIn("re-upload", body["answer"].lower())

    def test_rate_limiting_returns_429_with_retry_after(self):
        original_max = rate_limiter.max_requests
        rate_limiter.max_requests = 1
        rate_limiter.reset()
        try:
            first = self.client.post("/chat", json={"query": "   "})
            # Query validation happens inside handler, after rate_limiter dependency
            self.assertEqual(first.status_code, 400)
            second = self.client.post("/chat", json={"query": "   "})
            self.assertEqual(second.status_code, 429)
            self.assertIn("Retry-After", second.headers)
        finally:
            rate_limiter.max_requests = original_max
            rate_limiter.reset()


if __name__ == "__main__":
    unittest.main()
