import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from support import make_app, write_executable

from sakura.config import ROLE_NAMES, config_from_dict, default_config
from sakura.documents import DocumentError, chunk_text
from sakura.gateway import Gateway

REPO = Path(__file__).resolve().parents[1]


class EmbeddingServer:
    def __init__(self):
        self.requests = []
        self.available = True
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                if not outer.available or not self.path.endswith("/embeddings"):
                    self.send_response(503)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(body)
                inputs = body.get("input", [])
                if not isinstance(inputs, list):
                    inputs = [inputs]
                data = []
                for index, text in enumerate(inputs):
                    low = str(text).lower()
                    if "project" in low or "alpha" in low or "semantic" in low:
                        vector = [1.0, 0.0, 0.0]
                    elif "beta" in low or "guide" in low:
                        vector = [0.0, 1.0, 0.0]
                    else:
                        vector = [0.0, 0.0, 1.0]
                    data.append({"index": index, "embedding": vector})
                raw = json.dumps({"data": data}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.available = False
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.thread.join(timeout=2)
        except Exception:
            pass


class ToolServer:
    """Minimal non-streaming OpenAI-compatible server for planner tool tests."""

    def __init__(self, responder, models=("model-a",)):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path.endswith("/models"):
                    self._send({"data": [{"id": model} for model in models]})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(body)
                self._send(responder(body, len(outer.requests)))

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def chat_text(text):
    return {
        "choices": [
            {"message": {"content": text}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    }


def chat_tool_call(name, arguments):
    return {
        "choices": [
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 3},
    }


class DocumentTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self._make_root()

    def _make_root(self):
        self.root = self.tmp / "docs"
        (self.root / "sub").mkdir(parents=True)
        (self.root / "guide.md").write_text(
            "Alpha deployment guide\nRun tests before deploy.\n", encoding="utf-8"
        )
        (self.root / "sub" / "release.md").write_text(
            "Beta release notes line1\nline2 specialword\n", encoding="utf-8"
        )
        (self.root / "long.md").write_text(
            "\n".join(f"long line {i} filler filler filler" for i in range(80)),
            encoding="utf-8",
        )
        (self.root / "app.py").write_text(
            "def hello():\n    return 'code marker unique'\n", encoding="utf-8"
        )

    def open_app(self, config=None, subdir="app"):
        target = self.tmp / subdir
        target.mkdir(parents=True, exist_ok=True)
        app = make_app(target, config=config or default_config())
        self.addCleanup(app.close)
        return app


class DocumentIndexTests(DocumentTestCase):
    def test_text_index_exclusions_citations_search_and_verify(self):
        # Add files/dirs that must never be indexed.
        (self.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        (self.root / ".hidden.md").write_text("hidden marker\n", encoding="utf-8")
        (self.root / "secret.pem").write_text("private key marker\n", encoding="utf-8")
        (self.root / "secrets.json").write_text("{\"secret\": 1}\n", encoding="utf-8")
        (self.root / "id_rsa").write_text("ssh key marker\n", encoding="utf-8")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config.md").write_text("git marker\n", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "readme.md").write_text("module marker\n", encoding="utf-8")
        (self.root / "binary.md").write_bytes(b"\x00\x01binary marker")
        (self.root / "large.md").write_bytes(b"a" * (2 * 1024 * 1024 + 1))
        (self.root / "photo.png").write_bytes(b"not text")
        (self.root / "link.md").symlink_to(self.root / "guide.md")
        (self.root / "linkeddir").symlink_to(self.root / "sub")

        app = self.open_app()
        self.assertEqual(app.documents.list_roots(), [])
        self.assertEqual(app.documents.search("alpha")["results"], [])

        report = app.documents.add(self.root)
        self.assertEqual(report["root"], str(self.root.resolve()))
        self.assertEqual(report["indexed"], 4)
        self.assertEqual(report["documents"], 4)
        self.assertGreaterEqual(report["chunks"], 5)
        self.assertFalse(report["truncated"])
        skipped = report["skipped_counts"]
        self.assertGreaterEqual(skipped.get("excluded", 0), 5)
        self.assertEqual(skipped.get("binary"), 1)
        self.assertEqual(skipped.get("too_large"), 1)
        self.assertEqual(skipped.get("unsupported"), 1)
        self.assertEqual(skipped.get("symlink"), 1)
        self.assertEqual(skipped.get("unsupported"), 1)
        indexed_paths = {
            row["path"]
            for row in app.db.conn.execute("SELECT path FROM doc_documents").fetchall()
        }
        for forbidden in (".env", ".hidden.md", "secret.pem", "secrets.json", "id_rsa", "binary.md", "large.md", "photo.png", "link.md"):
            self.assertFalse(any(path.endswith("/" + forbidden) for path in indexed_paths), forbidden)
        self.assertFalse(any("/.git/" in path or "/node_modules/" in path for path in indexed_paths))
        self.assertNotIn("hidden marker", json.dumps(app.documents.search("hidden")["results"]))
        self.assertNotIn("git marker", json.dumps(app.documents.search("git")["results"]))
        self.assertNotIn("module marker", json.dumps(app.documents.search("module")["results"]))

        found = app.documents.search("specialword")
        self.assertEqual(found["mode"], "fts")
        self.assertEqual(found["embeddings"]["status"], "not_indexed")
        self.assertEqual(found["returned"], 1)
        result = found["results"][0]
        self.assertTrue(result["path"].endswith("/sub/release.md"))
        self.assertEqual((result["start_line"], result["end_line"]), (1, 2))
        self.assertEqual(result["citation"], f"{result['path']}:1-2")
        self.assertIn("[specialword]", result["snippet"])
        self.assertEqual(result["source_kind"], "text")

        found_code = app.documents.search("code marker")
        self.assertTrue(found_code["results"][0]["path"].endswith("/app.py"))
        self.assertEqual(found_code["results"][0]["citation"], f"{found_code['results'][0]['path']}:1-2")
        long_hits = app.documents.search("long line 79")
        self.assertEqual(long_hits["returned"], 1)
        self.assertTrue(long_hits["results"][0]["path"].endswith("/long.md"))
        self.assertGreaterEqual(long_hits["results"][0]["start_line"], 1)
        self.assertEqual(app.documents.search("specialword", limit=1)["returned"], 1)
        rooted = app.documents.search("specialword", root=self.root)
        self.assertEqual(rooted["returned"], 1)
        with self.assertRaises(DocumentError):
            app.documents.search("x", root=self.tmp)
        self.assertEqual(app.documents.search("absenttoken")["results"], [])

        verified = app.documents.verify()
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["summary"]["documents"], 4)
        self.assertEqual(verified["summary"]["chunks"], verified["summary"]["fts_rows"])

        # Grant rules: duplicate/overlap/sensitive/symlink roots are rejected.
        with self.assertRaises(DocumentError):
            app.documents.add(self.root)
        (self.root / "sub2").mkdir()
        with self.assertRaises(DocumentError):
            app.documents.add(self.root / "sub")
        with self.assertRaises(DocumentError):
            app.documents.add("~/.ssh")
        link_root = self.tmp / "docs-link"
        link_root.symlink_to(self.root)
        with self.assertRaises(DocumentError):
            app.documents.add(link_root)

    def test_chunk_text_line_ranges_and_long_lines(self):
        text = "line one\nline two\n" + ("x" * 30) + "\nline four"
        chunks = chunk_text(text, max_chars=12)
        self.assertTrue(chunks)
        self.assertEqual(chunks[0]["start_line"], 1)
        self.assertTrue(all(c["start_line"] <= c["end_line"] for c in chunks))
        self.assertTrue(all(c["char_count"] == len(c["content"]) for c in chunks))
        long_chunks = [c for c in chunks if c["start_line"] == 3 and c["end_line"] == 3]
        self.assertGreaterEqual(len(long_chunks), 3)
        self.assertEqual(chunks[-1]["end_line"], 4)

    def test_refresh_rebuild_remove_clear_and_missing_root(self):
        changes_root = self.tmp / "changes"
        changes_root.mkdir()
        a = changes_root / "a.md"
        b = changes_root / "b.md"
        c = changes_root / "c.md"
        a.write_text("alpha uniqueoldtoken\n", encoding="utf-8")
        b.write_text("beta keep marker\n", encoding="utf-8")
        c.write_text("gamma keep other\n", encoding="utf-8")
        app = self.open_app()
        first = app.documents.add(changes_root)
        self.assertEqual(first["indexed"], 3)
        self.assertEqual(app.documents.search("uniqueoldtoken")["returned"], 1)
        self.assertEqual(app.documents.search("beta")["returned"], 1)

        a.write_text("alpha uniquenewtoken\n", encoding="utf-8")
        b.unlink()
        refreshed = app.documents.refresh()
        root_report = refreshed["roots"][0]
        self.assertEqual(root_report["updated"], 1)
        self.assertEqual(root_report["removed"], 1)
        self.assertEqual(root_report["unchanged"], 1)
        self.assertEqual(app.documents.search("uniqueoldtoken")["results"], [])
        new_hits = app.documents.search("uniquenewtoken")
        self.assertEqual(new_hits["returned"], 1)
        self.assertTrue(new_hits["results"][0]["path"].endswith("/a.md"))
        self.assertEqual(app.documents.search("beta")["results"], [])
        self.assertEqual(app.documents.search("gamma")["returned"], 1)
        refreshed2 = app.documents.refresh()
        self.assertEqual(refreshed2["roots"][0]["unchanged"], 2)
        self.assertEqual(refreshed2["roots"][0]["updated"], 0)
        self.assertEqual(refreshed2["roots"][0]["removed"], 0)

        # Missing granted root leaves snapshot intact and reports root_missing.
        moved = self.tmp / "changes-moved"
        changes_root.rename(moved)
        missing = app.documents.refresh()
        self.assertEqual(missing["roots"][0]["error"], "root_missing")
        self.assertEqual(app.documents.search("uniquenewtoken")["returned"], 1)
        moved.rename(changes_root)

        rebuilt = app.documents.rebuild()
        self.assertEqual(rebuilt["roots"][0]["indexed"], 2)
        self.assertEqual(rebuilt["roots"][0]["updated"], 0)
        self.assertEqual(rebuilt["roots"][0]["unchanged"], 0)
        self.assertTrue(app.documents.verify()["ok"])
        self.assertEqual(app.documents.search("uniquenewtoken")["returned"], 1)

        removed = app.documents.remove(changes_root)
        self.assertEqual(removed["documents_removed"], 2)
        self.assertEqual(app.documents.list_roots(), [])
        self.assertEqual(app.documents.search("uniquenewtoken")["results"], [])
        self.assertTrue(app.documents.verify()["ok"])
        with self.assertRaises(DocumentError):
            app.documents.refresh()

        app.documents.add(changes_root)
        cleared = app.documents.clear()
        self.assertTrue(cleared["removed"])
        self.assertEqual(cleared["cleared"]["documents"], 2)
        self.assertEqual(app.documents.list_roots(), [])
        self.assertEqual(app.db.conn.execute("SELECT COUNT(*) FROM doc_chunks_fts").fetchone()[0], 0)
        self.assertTrue(app.documents.verify()["ok"])

    def test_pdf_docx_epub_extractors_and_missing_or_failing(self):
        ext_root = self.tmp / "extract-docs"
        ext_root.mkdir()
        (ext_root / "a.pdf").write_bytes(b"%PDF-fake")
        (ext_root / "b.docx").write_bytes(b"PK-fake-docx")
        (ext_root / "c.epub").write_bytes(b"PK-fake-epub")
        (ext_root / "d.md").write_text("plain text marker\n", encoding="utf-8")
        fakebin = self.tmp / "extractor-bin"
        fakebin.mkdir()
        write_executable(
            fakebin / "pdftotext",
            "#!/bin/sh\necho 'PDFEXTRACT unique pdf citation line'\n",
        )
        write_executable(
            fakebin / "pandoc",
            "#!/bin/sh\necho 'PANDOCEXTRACT unique pandoc line'\n",
        )
        app = self.open_app()
        with mock.patch.dict(
            os.environ, {"PATH": f"{fakebin}:{os.environ.get('PATH', '')}"}, clear=False
        ):
            report = app.documents.add(ext_root)
        self.assertEqual(report["indexed"], 4)
        self.assertEqual(report["documents"], 4)
        pdf_hit = app.documents.search("PDFEXTRACT")["results"][0]
        self.assertTrue(pdf_hit["path"].endswith("/a.pdf"))
        self.assertEqual(pdf_hit["source_kind"], "pdf")
        self.assertEqual(pdf_hit["citation"], f"{pdf_hit['path']}:1")
        pandoc_hits = app.documents.search("PANDOCEXTRACT")["results"]
        self.assertEqual({item["source_kind"] for item in pandoc_hits}, {"docx", "epub"})
        text_hit = app.documents.search("plain text marker")["results"][0]
        self.assertEqual(text_hit["source_kind"], "text")

        # Missing extractor skips PDFs with a reported reason.
        missing_root = self.tmp / "missing-extractor"
        missing_root.mkdir()
        (missing_root / "only.pdf").write_bytes(b"%PDF")
        emptybin = self.tmp / "empty-bin"
        emptybin.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(emptybin)}, clear=False):
            missing_report = app.documents.add(missing_root)
        self.assertEqual(missing_report["indexed"], 0)
        self.assertEqual(missing_report["skipped_counts"].get("extractor_missing"), 1)

        # Failing extractor is skipped, not fatal.
        fail_root = self.tmp / "failing-extractor"
        fail_root.mkdir()
        (fail_root / "bad.pdf").write_bytes(b"%PDF")
        failbin = self.tmp / "fail-bin"
        failbin.mkdir()
        write_executable(failbin / "pdftotext", "#!/bin/sh\nexit 1\n")
        with mock.patch.dict(os.environ, {"PATH": str(failbin)}, clear=False):
            fail_report = app.documents.add(fail_root)
        self.assertEqual(fail_report["indexed"], 0)
        self.assertEqual(fail_report["skipped_counts"].get("extractor_failed"), 1)
        self.assertTrue(app.documents.verify()["ok"])

    def test_optional_local_embeddings_hybrid_enable_disable_and_fallback(self):
        server = EmbeddingServer()
        self.addCleanup(server.close)
        config = config_from_dict(
            {
                "models": {
                    "providers": {
                        "embed-local": {
                            "type": "openai_compatible",
                            "base_url": server.base_url,
                            "locality": "local",
                            "timeout_s": 2.0,
                        }
                    },
                    "catalog": {
                        "embed-model": {
                            "provider": "embed-local",
                            "model": "embed-model",
                            "context_length": 4096,
                        }
                    },
                    "roles": {"embeddings": "embed-model"},
                }
            }
        )
        embed_root = self.tmp / "embed-docs"
        embed_root.mkdir()
        alpha_path = embed_root / "alpha.md"
        beta_path = embed_root / "beta.md"
        alpha_path.write_text("alpha project deployment plan\n", encoding="utf-8")
        beta_path.write_text("beta guide notes\n", encoding="utf-8")
        app = self.open_app(config=config, subdir="embed-app")
        report = app.documents.add(embed_root, embeddings=True)
        self.assertEqual(report["indexed"], 2)
        self.assertEqual(report["vectors_added"], 2)
        self.assertEqual(report["vectors"], 2)
        self.assertEqual(report["warnings"], [])
        self.assertTrue(report["embeddings_enabled"])
        status = app.documents.status()
        self.assertTrue(status["embeddings"]["configured"])
        self.assertEqual(status["embeddings"]["model"], "embed-model")
        self.assertEqual(status["embeddings"]["vector_models"], {"embed-model": 2})
        self.assertTrue(app.documents.verify()["ok"])

        # A query with no FTS keyword match still finds the semantically mapped doc.
        hybrid = app.documents.search("semanticproject")
        self.assertEqual(hybrid["mode"], "hybrid")
        self.assertTrue(hybrid["embeddings"]["used"])
        self.assertEqual(hybrid["embeddings"]["status"], "ok")
        self.assertEqual(hybrid["returned"], 1)
        self.assertTrue(hybrid["results"][0]["path"].endswith("/alpha.md"))
        self.assertIn("vector", hybrid["results"][0]["matches"])
        self.assertIn(alpha_path.name, hybrid["results"][0]["citation"])
        self.assertEqual(
            app.documents.search("semanticproject", use_embeddings=False)["results"], []
        )
        disabled = app.documents.search("semanticproject", use_embeddings=False)
        self.assertEqual(disabled["embeddings"]["status"], "disabled")
        self.assertEqual(disabled["mode"], "fts")

        # Disable embeddings on rebuild (clears vectors), then refresh adds them back.
        no_vec = app.documents.rebuild(embeddings=False)
        self.assertEqual(no_vec["roots"][0]["vectors"], 0)
        self.assertFalse(no_vec["roots"][0]["embeddings_enabled"])
        self.assertEqual(app.documents.search("semanticproject")["results"], [])
        reenabled = app.documents.refresh(embeddings=True)
        self.assertEqual(reenabled["roots"][0]["unchanged"], 2)
        self.assertEqual(reenabled["roots"][0]["vectors_added"], 2)
        self.assertTrue(reenabled["roots"][0]["embeddings_enabled"])
        self.assertEqual(app.documents.search("semanticproject")["returned"], 1)

        # Provider unavailable at query time: report and serve FTS results only.
        server.available = False
        fallback = app.documents.search("alpha")
        self.assertEqual(fallback["mode"], "fts")
        self.assertFalse(fallback["embeddings"]["used"])
        self.assertTrue(fallback["embeddings"]["status"].startswith("unavailable:"))
        self.assertEqual(fallback["returned"], 1)
        self.assertTrue(fallback["results"][0]["path"].endswith("/alpha.md"))

        # Provider unavailable at index time: FTS still indexes, warning reported.
        dead_config = config_from_dict(
            {
                "models": {
                    "providers": {
                        "embed-dead": {
                            "type": "openai_compatible",
                            "base_url": "http://127.0.0.1:1/v1",
                            "locality": "local",
                            "timeout_s": 0.2,
                        }
                    },
                    "catalog": {
                        "embed-model": {
                            "provider": "embed-dead",
                            "model": "embed-model",
                            "context_length": 4096,
                        }
                    },
                    "roles": {"embeddings": "embed-model"},
                }
            }
        )
        dead_root = self.tmp / "dead-embed-docs"
        dead_root.mkdir()
        (dead_root / "dead.md").write_text("alpha dead provider fallback\n", encoding="utf-8")
        dead_app = self.open_app(config=dead_config, subdir="dead-app")
        dead_report = dead_app.documents.add(dead_root, embeddings=True)
        self.assertEqual(dead_report["indexed"], 1)
        self.assertEqual(dead_report["vectors"], 0)
        self.assertTrue(dead_report["warnings"])
        dead_search = dead_app.documents.search("alpha")
        self.assertEqual(dead_search["mode"], "fts")
        self.assertEqual(dead_search["embeddings"]["status"], "not_indexed")
        self.assertEqual(dead_search["returned"], 1)

        # Cloud embeddings providers are rejected for local indexing.
        cloud_config = config_from_dict(
            {
                "models": {
                    "providers": {
                        "embed-cloud": {
                            "type": "cloud_openai_compatible",
                            "base_url": "https://example.invalid/v1",
                            "locality": "cloud",
                            "timeout_s": 0.2,
                        }
                    },
                    "catalog": {
                        "embed-cloud-model": {
                            "provider": "embed-cloud",
                            "model": "embed-cloud-model",
                            "context_length": 4096,
                        }
                    },
                    "roles": {"embeddings": "embed-cloud-model"},
                }
            }
        )
        cloud_root = self.tmp / "cloud-embed-docs"
        cloud_root.mkdir()
        (cloud_root / "cloud.md").write_text("alpha local only text\n", encoding="utf-8")
        cloud_app = self.open_app(config=cloud_config, subdir="cloud-embed-app")
        cloud_report = cloud_app.documents.add(cloud_root, embeddings=True)
        self.assertEqual(cloud_report["indexed"], 1)
        self.assertEqual(cloud_report["vectors"], 0)
        self.assertTrue(cloud_report["warnings"])
        self.assertFalse(cloud_app.documents.status()["embeddings"]["configured"])
        cloud_search = cloud_app.documents.search("alpha")
        self.assertEqual(cloud_search["returned"], 1)
        self.assertEqual(cloud_search["mode"], "fts")


class DocumentCapabilityPlannerTests(DocumentTestCase):
    def test_docs_search_capability_citations_policy_and_local_only_registry(self):
        app = self.open_app()
        app.documents.add(self.root)
        result = app.executor.execute(
            "docs.search",
            {"query": "specialword"},
            actor="user",
            source="deterministic",
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(len(result.output["results"]), 1)
        item = result.output["results"][0]
        self.assertIn("sub/release.md:1-2", item["citation"])
        self.assertIn("specialword", item["snippet"])
        self.assertIsNotNone(result.audit_id)
        check = app.registry.get("docs.search").verify_fn
        self.assertTrue(check(app.context(), {}, result.output).passed)
        for made_up in (
            {"citation": item["citation"].replace(":1-2", ":7-9")},  # the text names other lines than the result
            {"citation": item["citation"].replace(":1-2", ":7-9"), "start_line": 7, "end_line": 9},  # lines nobody indexed
            {"citation": item["citation"].replace("release.md", "other.md"), "path": item["path"].replace("release.md", "other.md")},
        ):
            self.assertFalse(check(app.context(), {}, {**result.output, "results": [{**item, **made_up}]}).passed, made_up)
        row = app.db.conn.execute(
            "SELECT capability_id, source, status FROM execution_records WHERE id=?",
            (result.audit_id,),
        ).fetchone()
        self.assertEqual((row["capability_id"], row["source"], row["status"]), ("docs.search", "deterministic", "succeeded"))

        denied = app.executor.execute(
            "docs.search",
            {"query": "x", "root": "~/.ssh"},
            actor="user",
            source="deterministic",
        )
        self.assertEqual(denied.status, "denied")

        local_tools = {
            tool["function"]["name"]
            for tool in app.registry.model_tools(locality="local")
        }
        cloud_tools = {
            tool["function"]["name"]
            for tool in app.registry.model_tools(locality="cloud")
        }
        self.assertIn("cap_docs__search", local_tools)
        self.assertNotIn("cap_docs__search", cloud_tools)
        self.assertEqual(
            app.registry.capability_for_tool_name("cap_docs__search", locality="local"),
            "docs.search",
        )
        self.assertIsNone(
            app.registry.capability_for_tool_name("cap_docs__search", locality="cloud")
        )

    def test_planner_uses_docs_search_locally_and_excludes_it_for_cloud(self):
        local_server = ToolServer(
            lambda body, n: (
                chat_tool_call("cap_docs__search", {"query": "specialtoken"})
                if n == 1
                else chat_text("Local answer cites guide")
            )
        )
        self.addCleanup(local_server.close)
        cloud_server = ToolServer(
            lambda body, n: (
                chat_tool_call("cap_docs__search", {"query": "specialtoken"})
                if n == 1
                else chat_text("Cloud answer without docs")
            )
        )
        self.addCleanup(cloud_server.close)
        config = config_from_dict(
            {
                "models": {
                    "providers": {
                        "local-test": {
                            "type": "openai_compatible",
                            "base_url": local_server.base_url,
                            "locality": "local",
                            "timeout_s": 3.0,
                        },
                        "cloud-test": {
                            "type": "cloud_openai_compatible",
                            "base_url": cloud_server.base_url,
                            "locality": "cloud",
                            "timeout_s": 3.0,
                        },
                    },
                    "catalog": {
                        "model-a": {
                            "provider": "local-test",
                            "model": "model-a",
                            "context_length": 4096,
                            "context_extended": 8192,
                        }
                    },
                    "roles": {
                        **{role: "model-a" for role in ROLE_NAMES},
                    },
                }
            }
        )
        app = self.open_app(config=config, subdir="planner-docs-app")
        docs_root = self.tmp / "planner-docs"
        docs_root.mkdir()
        doc_path = docs_root / "guide.md"
        doc_path.write_text("deployment guide specialtoken details\n", encoding="utf-8")
        app.documents.add(docs_root)

        result = app.planner.ask("find specialtoken", save=False)
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "Local answer cites guide")
        self.assertEqual(len(local_server.requests), 2)
        local_tool_names = {
            tool["function"]["name"]
            for tool in local_server.requests[0].get("tools", [])
        }
        self.assertIn("cap_docs__search", local_tool_names)
        tool_messages = [
            message
            for message in local_server.requests[1].get("messages", [])
            if message.get("role") == "tool"
        ]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("<untrusted_data", tool_messages[0]["content"])
        self.assertIn("guide.md", tool_messages[0]["content"])
        docs_audit_before = app.db.conn.execute(
            "SELECT COUNT(*) FROM execution_records WHERE capability_id = 'docs.search'"
        ).fetchone()[0]
        self.assertEqual(docs_audit_before, 1)

        cloud_result = app.planner.ask(
            "find specialtoken", explicit_provider="cloud-test", save=False
        )
        self.assertEqual(cloud_result.status, "succeeded", cloud_result.error)
        self.assertEqual(cloud_result.answer, "Cloud answer without docs")
        self.assertEqual(cloud_result.steps[0]["status"], "unknown_capability")
        cloud_tool_names = {
            tool["function"]["name"]
            for tool in cloud_server.requests[0].get("tools", [])
        }
        self.assertNotIn("cap_docs__search", cloud_tool_names)
        docs_audit_after = app.db.conn.execute(
            "SELECT COUNT(*) FROM execution_records WHERE capability_id = 'docs.search'"
        ).fetchone()[0]
        self.assertEqual(docs_audit_after, docs_audit_before)


class DocumentCliGatewayTests(DocumentTestCase):
    def setUp(self):
        super().setUp()
        # Root with a single marker file for deterministic CLI/Gateway checks.
        self.cli_root = self.tmp / "cli-docs"
        self.cli_root.mkdir()
        (self.cli_root / "guide.md").write_text(
            "CLI alpha guide uniqueclitoken\nsecond line\n", encoding="utf-8"
        )
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.tmp / "cli-home")
        self.env["SAKURA_CONFIG"] = str(self.tmp / "cli-home" / "config.toml")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=20,
        )

    def test_cli_docs_lifecycle_citations_and_health(self):
        res = self.run_cli("docs", "list")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("No document roots granted.", res.stdout)
        res = self.run_cli("docs", "add", str(self.cli_root), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        added = json.loads(res.stdout)
        self.assertEqual(added["indexed"], 1)
        self.assertEqual(added["documents"], 1)

        res = self.run_cli("docs", "list", "--json")
        roots = json.loads(res.stdout)
        self.assertEqual(roots[0]["root_path"], str(self.cli_root.resolve()))
        self.assertEqual(roots[0]["documents"], 1)
        res = self.run_cli("docs", "status", "--json")
        self.assertEqual(json.loads(res.stdout)["documents"], 1)
        res = self.run_cli("docs", "search", "uniqueclitoken", "--json")
        found = json.loads(res.stdout)
        self.assertEqual(found["returned"], 1)
        citation = found["results"][0]["citation"]
        self.assertTrue(citation.endswith("guide.md:1-2"))
        self.assertIn("[uniqueclitoken]", found["results"][0]["snippet"])
        res = self.run_cli("docs", "search", "uniqueclitoken", "--root", str(self.cli_root))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(citation, res.stdout)
        res = self.run_cli("docs", "search", "absent")
        self.assertIn("No matching documents.", res.stdout)
        res = self.run_cli("docs", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("health", "--json")
        health = json.loads(res.stdout)
        self.assertEqual(health["documents"]["documents"], 1)

        (self.cli_root / "guide.md").write_text(
            "CLI alpha guide uniquerefreshedtoken\n", encoding="utf-8"
        )
        res = self.run_cli("docs", "refresh", "--json")
        self.assertEqual(json.loads(res.stdout)["roots"][0]["updated"], 1)
        res = self.run_cli("docs", "search", "uniquerefreshedtoken", "--json")
        self.assertEqual(json.loads(res.stdout)["returned"], 1)
        self.assertEqual(json.loads(res.stdout)["results"][0]["citation"], f"{self.cli_root.resolve()}/guide.md:1")
        res = self.run_cli("docs", "rebuild", "--json")
        self.assertEqual(json.loads(res.stdout)["roots"][0]["indexed"], 1)
        res = self.run_cli("docs", "remove", str(self.cli_root), "--json")
        self.assertEqual(json.loads(res.stdout)["documents_removed"], 1)
        res = self.run_cli("docs", "list", "--json")
        self.assertEqual(json.loads(res.stdout), [])
        res = self.run_cli("docs", "add", str(self.tmp / "missing-root"))
        self.assertEqual(res.returncode, 1)
        self.assertIn("error:", res.stderr)
        res = self.run_cli("docs", "add", str(self.cli_root), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("docs", "clear", "--json")
        self.assertEqual(json.loads(res.stdout)["cleared"]["documents"], 1)
        # SENSITIVE PATH: ~/.ssh is rejected as a grant.
        res = self.run_cli("docs", "add", "~/.ssh")
        self.assertEqual(res.returncode, 1)

    def test_gateway_docs_commands(self):
        app = self.open_app(subdir="gateway-app")
        app.documents.add(self.cli_root)
        lines = iter(
            [
                "docs list",
                "docs status",
                "docs search uniqueclitoken",
                "docs search absent",
                "docs verify",
                "quit",
            ]
        )
        output = []
        gw = Gateway(
            app,
            input_fn=lambda prompt="": next(lines),
            output_fn=output.append,
            interactive=False,
        )
        self.assertEqual(gw.run(), 0)
        combined = "\n".join(output)
        self.assertIn(str(self.cli_root.resolve()), combined)
        self.assertIn("uniqueclitoken", combined)
        self.assertIn("guide.md:1-2", combined)
        self.assertIn("No matching documents.", combined)
        self.assertIn("ok: True", combined)


if __name__ == "__main__":
    unittest.main()
