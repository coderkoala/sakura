"""Explicit opt-in local document index with FTS5, citations and optional local embeddings.

Only explicitly granted roots are read. Index content lives in the owner-only Sakura
SQLite database (no background watcher or implicit filesystem ingestion); search reads
the stored snapshot until an explicit refresh/rebuild/remove/clear. Text/code is decoded
locally; PDF/DOCX/EPUB extraction uses installed local `pdftotext`/`pandoc` when available
(no downloads/network). Optional embeddings use only a configured loopback provider.
"""

import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from .plural import many
from .spreadsheets import SheetError
from .spreadsheets import text_of as table_text
from .capabilities import is_sensitive_path, off_limits
from .config import is_loopback_url
from .db import Database, utc_now
from .net import open_url
from .proc import run_process
from .words import FOUND_SOME, nearest

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_EXTRACTED_CHARS = 200_000
MAX_CHUNK_CHARS = 1200
MAX_FILES_PER_ROOT = 2000
MAX_EXTRACTOR_INPUT_BYTES = 20 * 1024 * 1024
EXTRACTOR_TIMEOUT_S = 20.0
EMBED_BATCH_SIZE = 32
MAX_SNIPPET_CHARS = 800
MAX_SKIPPED_SAMPLES = 100

TEXT_EXTENSIONS = frozenset(
    {
        ".txt", ".md", ".markdown", ".rst", ".org", ".adoc",
        ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json",
        ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".csv", ".tsv",
        ".xml", ".html", ".htm", ".css", ".scss", ".sass", ".less",
        ".sh", ".bash", ".zsh", ".fish", ".sql",
        ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".rs", ".go", ".java",
        ".kt", ".kts", ".swift", ".rb", ".php", ".lua", ".pl", ".pm", ".r",
        ".scala", ".vue", ".svelte", ".astro", ".graphql", ".proto",
    }
)
SPECIAL_TEXT_NAMES = frozenset({"Dockerfile", "Makefile", "README", "LICENSE", "CHANGELOG"})
EXTRACTOR_EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".epub": "epub", ".odt": "odt", ".xlsx": "xlsx", ".ods": "ods"}
SKIP_DIR_NAMES = frozenset(
    {
        "node_modules", "__pycache__", "venv", "dist", "build", "target",
        "coverage", "htmlcov", "site-packages",
    }
)
SECRET_SUFFIXES = (
    ".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx", ".gpg", ".asc",
    ".age", ".pass", ".secret", ".keystore",
)
SECRET_NAMES = frozenset(
    {
        "credentials", "credentials.json", "secrets.json", "secrets.yaml",
        "secrets.yml", "id_rsa", "id_ed25519", "authorized_keys", "known_hosts",
        "sudo.pass", "askpass",
    }
)


class DocumentError(ValueError):
    pass


class DocumentEmbeddingError(DocumentError):
    pass


class _Skip(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _is_secret_like(path: Path) -> bool:
    name = path.name.lower()
    if name.startswith("."):
        return True
    if name in SECRET_NAMES:
        return True
    if name.startswith(("credentials.", "secrets.", "id_rsa", "id_ed25519")):
        return True
    return any(name.endswith(suffix) for suffix in SECRET_SUFFIXES)


def _skip_dir(path: Path) -> bool:
    name = path.name
    if name.startswith("."):
        return True
    if name in SKIP_DIR_NAMES:
        return True
    if path.is_symlink():
        return True
    return is_sensitive_path(path)


def _extension_supported(path: Path) -> bool:
    if path.name in SPECIAL_TEXT_NAMES:
        return True
    ext = path.suffix.lower()
    return ext in TEXT_EXTENSIONS or ext in EXTRACTOR_EXTENSIONS


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _read_text_document(path: Path) -> tuple[str, str]:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise _Skip("io_error") from exc
    if size > MAX_FILE_BYTES:
        raise _Skip("too_large")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise _Skip("io_error") from exc
    if len(raw) > MAX_FILE_BYTES:
        raise _Skip("too_large")
    if b"\x00" in raw[:8192] or b"\x00" in raw:
        raise _Skip("binary")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _Skip("not_utf8") from exc
    return text, "text"


def _run_extractor(argv: list[str], source_kind: str) -> tuple[str, str]:
    result = run_process(
        argv,
        timeout_s=EXTRACTOR_TIMEOUT_S,
        max_output_chars=MAX_EXTRACTED_CHARS + 1,
    )
    if result.cancelled:
        raise _Skip("extractor_cancelled")
    if result.timed_out:
        raise _Skip("extractor_timeout")
    if result.error or result.returncode != 0:
        raise _Skip("extractor_failed")
    text = result.stdout or ""
    return text, source_kind


def _extract_text(path: Path) -> tuple[str, str]:
    ext = path.suffix.lower()
    if ext in TEXT_EXTENSIONS or path.name in SPECIAL_TEXT_NAMES:
        text, source_kind = _read_text_document(path)
    elif ext in EXTRACTOR_EXTENSIONS:
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise _Skip("io_error") from exc
        if size > MAX_EXTRACTOR_INPUT_BYTES:
            raise _Skip("too_large")
        source_kind = EXTRACTOR_EXTENSIONS[ext]
        if ext == ".pdf":
            binary = shutil.which("pdftotext")
            if not binary:
                raise _Skip("extractor_missing")
            text, source_kind = _run_extractor(
                [binary, "-layout", str(path), "-"], "pdf"
            )
        elif ext in (".xlsx", ".ods"):
            try:
                text = table_text(path)
            except SheetError as exc:
                raise _Skip("extractor_failed") from exc
        else:
            binary = shutil.which("pandoc")
            if not binary:
                raise _Skip("extractor_missing")
            text, source_kind = _run_extractor(
                [binary, "-t", "plain", str(path)], source_kind
            )
    else:
        raise _Skip("unsupported")
    if not text.strip():
        raise _Skip("empty")
    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS]
    return text, source_kind


def chunk_text(text: str, *, max_chars: int = MAX_CHUNK_CHARS) -> list[dict[str, Any]]:
    lines = text.splitlines()
    chunks: list[dict[str, Any]] = []
    buffer: list[str] = []
    buffer_len = 0
    start_line: int | None = None

    def flush(end_line: int) -> None:
        nonlocal buffer, buffer_len, start_line
        if buffer and start_line is not None:
            content = "\n".join(buffer).strip()
            if content:
                chunks.append(
                    {
                        "start_line": start_line,
                        "end_line": max(start_line, end_line),
                        "content": content,
                        "char_count": len(content),
                    }
                )
        buffer = []
        buffer_len = 0
        start_line = None

    for lineno, line in enumerate(lines, 1):
        if len(line) > max_chars:
            flush(lineno - 1)
            for offset in range(0, len(line), max_chars):
                piece = line[offset : offset + max_chars].strip()
                if piece:
                    chunks.append(
                        {
                            "start_line": lineno,
                            "end_line": lineno,
                            "content": piece,
                            "char_count": len(piece),
                        }
                    )
            continue
        if buffer and buffer_len + 1 + len(line) > max_chars:
            flush(lineno - 1)
        if not buffer:
            start_line = lineno
            buffer_len = len(line)
        else:
            buffer_len += 1 + len(line)
        buffer.append(line)
    flush(len(lines))
    return chunks


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


NO_MARKS = str.maketrans("", "", "[]")


def _modified_at(ns: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(ns) / 1_000_000_000).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _excerpt(content: str) -> str:
    text = " ".join(str(content).split())
    return text[:MAX_SNIPPET_CHARS]


def citation_text(path: str, start_line: int, end_line: int) -> str:
    if start_line == end_line:
        return f"{path}:{start_line}"
    return f"{path}:{start_line}-{end_line}"


class DocumentIndex:
    def __init__(self, db: Database, config):
        self.db = db
        self.config = config

    # ---- grant/path helpers ---------------------------------------------

    def _resolve_grant_path(self, root: str | Path, cwd: str | None = None) -> Path:
        if not isinstance(root, (str, Path)) or not str(root).strip():
            raise DocumentError("document root must be a non-empty path")
        raw = Path(str(root)).expanduser()
        if not raw.is_absolute():
            raw = Path(cwd or os.getcwd()) / raw
        if raw.is_symlink():
            raise DocumentError(f"document root cannot be a symlink: {raw}")
        resolved = raw.resolve(strict=False)
        if is_sensitive_path(resolved):
            raise DocumentError(f"refusing sensitive document root: {resolved}")
        return resolved

    def _root_row(self, root_path: str) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM doc_roots WHERE root_path = ?", (root_path,)
        ).fetchone()
        return dict(row) if row else None

    def _list_roots(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            """SELECT r.*,
                      (SELECT COUNT(*) FROM doc_documents d WHERE d.root_id = r.id) AS documents,
                      (SELECT COUNT(*) FROM doc_chunks c
                         JOIN doc_documents d ON d.id = c.document_id
                        WHERE d.root_id = r.id) AS chunks,
                      (SELECT COUNT(*) FROM doc_chunk_vectors v
                         JOIN doc_chunks c ON c.id = v.chunk_id
                         JOIN doc_documents d ON d.id = c.document_id
                        WHERE d.root_id = r.id) AS vectors
               FROM doc_roots r ORDER BY r.root_path ASC"""
        ).fetchall()
        roots = []
        for row in rows:
            item = dict(row)
            item["embeddings_enabled"] = bool(item.get("embeddings_enabled"))
            roots.append(item)
        return roots

    def list_roots(self) -> list[dict[str, Any]]:
        return self._list_roots()

    # ---- embeddings config/transport ------------------------------------

    def _embeddings_settings(self) -> tuple[str, Any]:
        category = self.config.roles.get("embeddings")
        if not category:
            raise DocumentEmbeddingError("embeddings role is not configured")
        entry = self.config.catalog.get(category)
        if entry is None:
            raise DocumentEmbeddingError("embeddings catalog entry is missing")
        provider = self.config.providers.get(entry.provider)
        if provider is None:
            raise DocumentEmbeddingError("embeddings provider is missing")
        if provider.locality != "local" or not is_loopback_url(provider.base_url):
            raise DocumentEmbeddingError(
                "embeddings provider must be a configured local loopback provider"
            )
        return entry.model, provider

    def _embed_texts(self, texts: list[str]) -> tuple[list[list[float]], str]:
        model, provider = self._embeddings_settings()
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if provider.api_key_env:
            key = os.environ.get(provider.api_key_env)
            if key:
                headers["Authorization"] = f"Bearer {key}"
        url = provider.base_url.rstrip("/") + "/embeddings"
        timeout = min(float(provider.timeout_s), 30.0)
        vectors: list[list[float]] = []
        for offset in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[offset : offset + EMBED_BATCH_SIZE]
            body = {"model": model, "input": batch}
            request = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with open_url(request, timeout=timeout) as response:
                    raw = response.read(16 * 1024 * 1024)
                payload = json.loads(raw.decode("utf-8"))
                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, list) or len(data) != len(batch):
                    raise DocumentEmbeddingError(
                        "embeddings response count mismatch"
                    )
                ordered = sorted(
                    data,
                    key=lambda item: item.get("index", 0) if isinstance(item, dict) else 0,
                )
                for item in ordered:
                    vector = item.get("embedding") if isinstance(item, dict) else None
                    if not isinstance(vector, list) or not vector or not all(
                        isinstance(value, (int, float)) and not isinstance(value, bool)
                        for value in vector
                    ):
                        raise DocumentEmbeddingError(
                            "embeddings response contains an invalid vector"
                        )
                    vectors.append([float(value) for value in vector])
            except DocumentEmbeddingError:
                raise
            except urllib.error.HTTPError as exc:
                body_text = ""
                try:
                    body_text = exc.read(2048).decode("utf-8", errors="replace")
                except Exception:
                    pass
                finally:
                    try:
                        exc.close()
                    except Exception:
                        pass
                raise DocumentEmbeddingError(
                    f"local embeddings HTTP {exc.code}: {body_text[:200]}"
                ) from exc
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
                raise DocumentEmbeddingError(
                    f"local embeddings unavailable: {exc}"
                ) from exc
        return vectors, model

    # ---- document storage ------------------------------------------------

    def _delete_document(self, doc_id: int) -> None:
        self.db.conn.execute(
            """DELETE FROM doc_chunk_vectors
               WHERE chunk_id IN (SELECT id FROM doc_chunks WHERE document_id = ?)""",
            (int(doc_id),),
        )
        self.db.conn.execute(
            "DELETE FROM doc_chunks WHERE document_id = ?", (int(doc_id),)
        )
        self.db.conn.execute("DELETE FROM doc_documents WHERE id = ?", (int(doc_id),))

    def _replace_document(
        self,
        root_id: int,
        path: Path,
        source_kind: str,
        sha256: str,
        stat_result: os.stat_result,
        text: str,
        chunks: list[dict[str, Any]],
        vectors: list[list[float]] | None,
        embedding_model: str | None,
    ) -> None:
        path_str = str(path)
        now = utc_now()
        existing = self.db.conn.execute(
            "SELECT id FROM doc_documents WHERE path = ?", (path_str,)
        ).fetchone()
        try:
            if existing:
                self._delete_document(int(existing["id"]))
            cur = self.db.conn.execute(
                """INSERT INTO doc_documents(
                       root_id, path, source_kind, sha256, size_bytes, mtime_ns,
                       extracted_chars, chunk_count, indexed_at
                   ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    root_id,
                    path_str,
                    source_kind,
                    sha256,
                    int(stat_result.st_size),
                    int(stat_result.st_mtime_ns),
                    len(text),
                    len(chunks),
                    now,
                ),
            )
            document_id = int(cur.lastrowid)
            for index, chunk in enumerate(chunks):
                chunk_cur = self.db.conn.execute(
                    """INSERT INTO doc_chunks(
                           document_id, chunk_index, start_line, end_line,
                           content, char_count
                       ) VALUES(?,?,?,?,?,?)""",
                    (
                        document_id,
                        index,
                        int(chunk["start_line"]),
                        int(chunk["end_line"]),
                        chunk["content"],
                        int(chunk["char_count"]),
                    ),
                )
                if (
                    vectors is not None
                    and embedding_model
                    and index < len(vectors)
                ):
                    vector = vectors[index]
                    self.db.conn.execute(
                        """INSERT INTO doc_chunk_vectors(
                               chunk_id, model, dim, vector_json, created_at
                           ) VALUES(?,?,?,?,?)""",
                        (
                            int(chunk_cur.lastrowid),
                            embedding_model,
                            len(vector),
                            json.dumps(vector, separators=(",", ":")),
                            now,
                        ),
                    )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise

    # ---- indexing --------------------------------------------------------

    def _record_skip(
        self,
        skipped_counts: dict[str, int],
        skipped_samples: list[dict[str, str]],
        path: Path,
        reason: str,
    ) -> None:
        skipped_counts[reason] = skipped_counts.get(reason, 0) + 1
        if len(skipped_samples) < MAX_SKIPPED_SAMPLES:
            skipped_samples.append({"path": str(path), "reason": reason})

    def _index_root(self, root_row: dict[str, Any], *, force_embeddings: bool | None = None) -> dict[str, Any]:
        root_id = int(root_row["id"])
        root_path = Path(root_row["root_path"])
        embeddings_enabled = (
            bool(root_row.get("embeddings_enabled"))
            if force_embeddings is None
            else bool(force_embeddings)
        )
        if force_embeddings is not None:
            self.db.conn.execute(
                "UPDATE doc_roots SET embeddings_enabled=?, updated_at=? WHERE id=?",
                (1 if force_embeddings else 0, utc_now(), root_id),
            )
            if not force_embeddings:
                self.db.conn.execute(
                    """DELETE FROM doc_chunk_vectors
                       WHERE chunk_id IN (
                           SELECT c.id FROM doc_chunks c
                           JOIN doc_documents d ON d.id = c.document_id
                           WHERE d.root_id = ?
                       )""",
                    (root_id,),
                )
            self.db.conn.commit()
        existing_rows = self.db.conn.execute(
            "SELECT * FROM doc_documents WHERE root_id = ?", (root_id,)
        ).fetchall()
        existing = {row["path"]: dict(row) for row in existing_rows}
        skipped_counts: dict[str, int] = {}
        skipped_samples: list[dict[str, str]] = []
        warnings: list[str] = []
        warning_set: set[str] = set()
        if embeddings_enabled:
            try:
                embedding_model, _ = self._embeddings_settings()
            except DocumentEmbeddingError as exc:
                embedding_model = None
                msg = str(exc)
                warnings.append(msg)
                warning_set.add(msg)
        else:
            embedding_model = None
        indexed = 0
        updated = 0
        unchanged = 0
        chunks_added = 0
        vectors_added = 0
        successful_paths: set[str] = set()
        file_count = 0
        truncated = False
        for current, dirs, files in os.walk(root_path, topdown=True, followlinks=False):
            current_path = Path(current)
            kept_dirs: list[str] = []
            for name in sorted(dirs):
                candidate = current_path / name
                if candidate.is_symlink() or _skip_dir(candidate):
                    continue
                kept_dirs.append(name)
            dirs[:] = kept_dirs
            for name in sorted(files):
                path = current_path / name
                file_count += 1
                if file_count > MAX_FILES_PER_ROOT:
                    truncated = True
                    break
                if path.is_symlink():
                    self._record_skip(skipped_counts, skipped_samples, path, "symlink")
                    continue
                try:
                    stat_result = path.stat()
                except OSError:
                    self._record_skip(skipped_counts, skipped_samples, path, "io_error")
                    continue
                if not stat.S_ISREG(stat_result.st_mode):
                    self._record_skip(skipped_counts, skipped_samples, path, "not_regular")
                    continue
                if name.startswith(".") or is_sensitive_path(path) or _is_secret_like(path):
                    self._record_skip(skipped_counts, skipped_samples, path, "excluded")
                    continue
                if not _extension_supported(path):
                    self._record_skip(skipped_counts, skipped_samples, path, "unsupported")
                    continue
                path_str = str(path)
                try:
                    sha256 = _sha256_file(path)
                except OSError:
                    self._record_skip(skipped_counts, skipped_samples, path, "io_error")
                    continue
                previous = existing.get(path_str)
                if previous and previous.get("sha256") == sha256:
                    if embeddings_enabled and embedding_model:
                        doc_id = int(previous["id"])
                        existing_vectors = int(
                            self.db.conn.execute(
                                """SELECT COUNT(*) FROM doc_chunk_vectors v
                                   JOIN doc_chunks c ON c.id = v.chunk_id
                                   WHERE c.document_id = ? AND v.model = ?""",
                                (doc_id, embedding_model),
                            ).fetchone()[0]
                        )
                        if existing_vectors < int(previous.get("chunk_count") or 0):
                            chunk_rows = self.db.conn.execute(
                                "SELECT id, content FROM doc_chunks WHERE document_id = ? ORDER BY chunk_index",
                                (doc_id,),
                            ).fetchall()
                            try:
                                vectors, embedding_model = self._embed_texts(
                                    [row["content"] for row in chunk_rows]
                                )
                            except DocumentEmbeddingError as exc:
                                msg = str(exc)
                                if msg not in warning_set:
                                    warnings.append(msg)
                                    warning_set.add(msg)
                            else:
                                try:
                                    self.db.conn.execute(
                                        """DELETE FROM doc_chunk_vectors
                                           WHERE chunk_id IN (SELECT id FROM doc_chunks WHERE document_id = ?)""",
                                        (doc_id,),
                                    )
                                    now_vector = utc_now()
                                    for row, vector in zip(chunk_rows, vectors):
                                        self.db.conn.execute(
                                            """INSERT INTO doc_chunk_vectors(
                                                   chunk_id, model, dim, vector_json, created_at
                                               ) VALUES(?,?,?,?,?)""",
                                            (
                                                int(row["id"]),
                                                embedding_model,
                                                len(vector),
                                                json.dumps(vector, separators=(",", ":")),
                                                now_vector,
                                            ),
                                        )
                                    self.db.conn.commit()
                                    vectors_added += len(vectors)
                                except Exception:
                                    self.db.conn.rollback()
                    unchanged += 1
                    successful_paths.add(path_str)
                    continue
                try:
                    text, source_kind = _extract_text(path)
                    if off_limits(text):
                        raise _Skip("excluded")
                    chunks = chunk_text(text)
                    if not chunks:
                        raise _Skip("empty")
                except _Skip as exc:
                    self._record_skip(
                        skipped_counts, skipped_samples, path, exc.reason
                    )
                    continue
                vectors: list[list[float]] | None = None
                if embeddings_enabled:
                    try:
                        vectors, embedding_model = self._embed_texts(
                            [chunk["content"] for chunk in chunks]
                        )
                    except DocumentEmbeddingError as exc:
                        vectors = None
                        msg = str(exc)
                        if msg not in warning_set:
                            warnings.append(msg)
                            warning_set.add(msg)
                try:
                    self._replace_document(
                        root_id,
                        path,
                        source_kind,
                        sha256,
                        stat_result,
                        text,
                        chunks,
                        vectors,
                        embedding_model,
                    )
                except OSError:
                    self._record_skip(skipped_counts, skipped_samples, path, "io_error")
                    continue
                except Exception as exc:
                    self._record_skip(skipped_counts, skipped_samples, path, "store_error")
                    msg = f"failed to store {path}: {exc}"
                    if msg not in warning_set:
                        warnings.append(msg)
                        warning_set.add(msg)
                    continue
                if previous:
                    updated += 1
                else:
                    indexed += 1
                chunks_added += len(chunks)
                if vectors:
                    vectors_added += len(vectors)
                successful_paths.add(path_str)
            if truncated:
                break
        removed = 0
        if not truncated:
            stale = [path for path in existing if path not in successful_paths]
            for path_str in stale:
                doc = self.db.conn.execute(
                    "SELECT id FROM doc_documents WHERE path = ? AND root_id = ?",
                    (path_str, root_id),
                ).fetchone()
                if doc:
                    self._delete_document(int(doc["id"]))
                    removed += 1
            if stale:
                self.db.conn.commit()
        now = utc_now()
        self.db.conn.execute(
            "UPDATE doc_roots SET updated_at=?, last_indexed_at=? WHERE id=?",
            (now, now, root_id),
        )
        self.db.conn.commit()
        docs_count = int(
            self.db.conn.execute(
                "SELECT COUNT(*) FROM doc_documents WHERE root_id = ?", (root_id,)
            ).fetchone()[0]
        )
        chunks_count = int(
            self.db.conn.execute(
                """SELECT COUNT(*) FROM doc_chunks c
                   JOIN doc_documents d ON d.id = c.document_id
                   WHERE d.root_id = ?""",
                (root_id,),
            ).fetchone()[0]
        )
        vectors_count = int(
            self.db.conn.execute(
                """SELECT COUNT(*) FROM doc_chunk_vectors v
                   JOIN doc_chunks c ON c.id = v.chunk_id
                   JOIN doc_documents d ON d.id = c.document_id
                   WHERE d.root_id = ?""",
                (root_id,),
            ).fetchone()[0]
        )
        return {
            "root_id": root_id,
            "root": str(root_path),
            "indexed": indexed,
            "updated": updated,
            "unchanged": unchanged,
            "removed": removed,
            "documents": docs_count,
            "chunks": chunks_count,
            "vectors": vectors_count,
            "chunks_added": chunks_added,
            "vectors_added": vectors_added,
            "skipped_counts": skipped_counts,
            "skipped_samples": skipped_samples,
            "truncated": truncated,
            "embeddings_enabled": embeddings_enabled,
            "embeddings_model": embedding_model,
            "warnings": warnings,
        }

    def add(self, root: str | Path, *, embeddings: bool = False, cwd: str | None = None) -> dict[str, Any]:
        path = self._resolve_grant_path(root, cwd)
        if not path.is_dir():
            raise DocumentError(f"document root is not a directory: {path}")
        root_str = str(path)
        existing = self._root_row(root_str)
        if existing:
            raise DocumentError(f"document root already granted: {path}")
        for row in self._list_roots():
            other = Path(row["root_path"])
            if path == other or path.is_relative_to(other) or other.is_relative_to(path):
                raise DocumentError(
                    f"document root overlaps existing grant {other}; remove it first"
                )
        now = utc_now()
        try:
            cur = self.db.conn.execute(
                """INSERT INTO doc_roots(
                       root_path, embeddings_enabled, created_at, updated_at
                   ) VALUES(?,?,?,?)""",
                (root_str, 1 if embeddings else 0, now, now),
            )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        root_id = int(cur.lastrowid)
        root_row = {
            "id": root_id,
            "root_path": root_str,
            "embeddings_enabled": 1 if embeddings else 0,
        }
        try:
            return self._index_root(root_row)
        except Exception:
            # Leave an empty grant? Clean up on hard failure.
            try:
                for row in self.db.conn.execute(
                    "SELECT id FROM doc_documents WHERE root_id = ?", (root_id,)
                ).fetchall():
                    self._delete_document(int(row["id"]))
                self.db.conn.execute("DELETE FROM doc_roots WHERE id = ?", (root_id,))
                self.db.conn.commit()
            except Exception:
                self.db.conn.rollback()
            raise

    def _target_roots(self, root: str | Path | None, cwd: str | None = None) -> list[dict[str, Any]]:
        if root is not None:
            path = self._resolve_grant_path(root, cwd)
            row = self._root_row(str(path))
            if row is None:
                raise DocumentError(f"document root is not granted: {path}")
            return [row]
        rows = self.db.conn.execute(
            "SELECT * FROM doc_roots ORDER BY root_path ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _totals(reports: list[dict[str, Any]]) -> dict[str, int]:
        keys = (
            "indexed", "updated", "unchanged", "removed",
            "documents", "chunks", "vectors", "chunks_added", "vectors_added",
        )
        totals = {key: 0 for key in keys}
        for report in reports:
            for key in keys:
                totals[key] += int(report.get(key, 0))
        totals["roots"] = len(reports)
        return totals

    def refresh(
        self,
        root: str | Path | None = None,
        *,
        embeddings: bool | None = None,
        cwd: str | None = None,
    ) -> dict[str, Any]:
        targets = self._target_roots(root, cwd)
        if not targets:
            raise DocumentError("no document roots are granted")
        reports: list[dict[str, Any]] = []
        for row in targets:
            path = Path(row["root_path"])
            if not path.is_dir():
                reports.append(
                    {
                        "root_id": row["id"],
                        "root": row["root_path"],
                        "error": "root_missing",
                        "warnings": ["granted root is missing or not a directory; snapshot left unchanged"],
                    }
                )
                continue
            reports.append(
                self._index_root(row, force_embeddings=embeddings)
            )
        return {"roots": reports, "totals": self._totals(reports)}

    def rebuild(
        self,
        root: str | Path | None = None,
        *,
        embeddings: bool | None = None,
        cwd: str | None = None,
    ) -> dict[str, Any]:
        targets = self._target_roots(root, cwd)
        if not targets:
            raise DocumentError("no document roots are granted")
        reports: list[dict[str, Any]] = []
        for row in targets:
            root_id = int(row["id"])
            path = Path(row["root_path"])
            if not path.is_dir():
                reports.append(
                    {
                        "root_id": root_id,
                        "root": row["root_path"],
                        "error": "root_missing",
                        "warnings": ["granted root is missing or not a directory; rebuild skipped"],
                    }
                )
                continue
            try:
                for doc in self.db.conn.execute(
                    "SELECT id FROM doc_documents WHERE root_id = ?", (root_id,)
                ).fetchall():
                    self._delete_document(int(doc["id"]))
                if embeddings is not None:
                    self.db.conn.execute(
                        "UPDATE doc_roots SET embeddings_enabled=?, updated_at=? WHERE id=?",
                        (1 if embeddings else 0, utc_now(), root_id),
                    )
                self.db.conn.commit()
            except Exception:
                self.db.conn.rollback()
                raise
            refreshed = self._root_row(str(path))
            reports.append(
                self._index_root(
                    refreshed or row,
                    force_embeddings=embeddings,
                )
            )
        return {"roots": reports, "totals": self._totals(reports)}

    def remove(self, root: str | Path, *, cwd: str | None = None) -> dict[str, Any]:
        path = self._resolve_grant_path(root, cwd)
        row = self._root_row(str(path))
        if row is None:
            raise DocumentError(f"document root is not granted: {path}")
        root_id = int(row["id"])
        documents_count = int(
            self.db.conn.execute(
                "SELECT COUNT(*) FROM doc_documents WHERE root_id = ?", (root_id,)
            ).fetchone()[0]
        )
        chunks_count = int(
            self.db.conn.execute(
                """SELECT COUNT(*) FROM doc_chunks c
                   JOIN doc_documents d ON d.id = c.document_id
                   WHERE d.root_id = ?""",
                (root_id,),
            ).fetchone()[0]
        )
        vectors_count = int(
            self.db.conn.execute(
                """SELECT COUNT(*) FROM doc_chunk_vectors v
                   JOIN doc_chunks c ON c.id = v.chunk_id
                   JOIN doc_documents d ON d.id = c.document_id
                   WHERE d.root_id = ?""",
                (root_id,),
            ).fetchone()[0]
        )
        try:
            self.db.conn.execute(
                """DELETE FROM doc_chunk_vectors
                   WHERE chunk_id IN (
                       SELECT c.id FROM doc_chunks c
                       JOIN doc_documents d ON d.id = c.document_id
                       WHERE d.root_id = ?
                   )""",
                (root_id,),
            )
            self.db.conn.execute(
                """DELETE FROM doc_chunks
                   WHERE document_id IN (SELECT id FROM doc_documents WHERE root_id = ?)""",
                (root_id,),
            )
            self.db.conn.execute(
                "DELETE FROM doc_documents WHERE root_id = ?", (root_id,)
            )
            self.db.conn.execute("DELETE FROM doc_roots WHERE id = ?", (root_id,))
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        self.db.secure_vacuum()
        return {
            "removed_root": str(path),
            "root_id": root_id,
            "documents_removed": documents_count,
            "chunks_removed": chunks_count,
            "vectors_removed": vectors_count,
        }

    def clear(self) -> dict[str, Any]:
        counts = {
            "roots": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_roots").fetchone()[0]),
            "documents": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_documents").fetchone()[0]),
            "chunks": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunks").fetchone()[0]),
            "vectors": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunk_vectors").fetchone()[0]),
        }
        try:
            self.db.conn.execute("DELETE FROM doc_chunk_vectors")
            self.db.conn.execute("DELETE FROM doc_chunks")
            self.db.conn.execute("DELETE FROM doc_documents")
            self.db.conn.execute("DELETE FROM doc_roots")
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        self.db.secure_vacuum()
        return {"cleared": counts, "removed": bool(any(counts.values()))}

    # ---- search ----------------------------------------------------------

    def _embeddings_status_unavailable(self, reason: str) -> dict[str, Any]:
        return {"used": False, "model": None, "status": f"unavailable: {reason}"}

    def holds(self, path: str, start_line: int, end_line: int, snippet: str) -> bool:
        """Whether the index has this text in exactly these lines of this file, so that a citation can be checked."""
        def bare(text: str) -> str:  # a snippet has its spaces made even and [marks] around what was found
            return " ".join(text.translate(NO_MARKS).split())

        said = bare(snippet.removeprefix("...").removesuffix("..."))
        rows = self.db.conn.execute(
            "SELECT c.content FROM doc_chunks c JOIN doc_documents d ON d.id = c.document_id "
            "WHERE d.path = ? AND c.start_line = ? AND c.end_line = ?",
            (path, start_line, end_line),
        )
        return bool(said) and any(said in bare(row["content"]) for row in rows)

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        root: str | Path | None = None,
        use_embeddings: bool = True,
        cwd: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(query, str) or not query.strip():
            raise DocumentError("document search query must be non-empty")
        limit = max(1, min(int(limit), 50))
        root_filter: str | None = None
        if root is not None:
            path = self._resolve_grant_path(root, cwd)
            if self._root_row(str(path)) is None:
                raise DocumentError(f"document root is not granted: {path}")
            root_filter = str(path)
        tokens = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
        if not tokens:
            raise DocumentError("document search query has no searchable terms")
        candidate_limit = min(200, max(limit * 5, 20))
        clauses = []
        params: list[Any] = []
        if root_filter is not None:
            clauses.append("r.root_path = ?")
            params.append(root_filter)
        extra = (" AND " + " AND ".join(clauses)) if clauses else ""
        match = " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
        results: dict[int, dict[str, Any]] = {}
        note = ""

        def found(match: str, only: str = "") -> list[sqlite3.Row]:
            return self.db.conn.execute(
                f"""SELECT c.id AS chunk_id, c.document_id, c.chunk_index,
                           c.start_line, c.end_line, c.content,
                           d.path, d.source_kind, d.sha256, d.indexed_at, d.mtime_ns,
                           r.root_path,
                           snippet(doc_chunks_fts, 0, '[', ']', '...', 40) AS snippet,
                           bm25(doc_chunks_fts) AS rank
                    FROM doc_chunks_fts
                    JOIN doc_chunks c ON c.id = doc_chunks_fts.rowid
                    JOIN doc_documents d ON d.id = c.document_id
                    JOIN doc_roots r ON r.id = d.root_id
                    WHERE doc_chunks_fts MATCH ?{extra}{only}
                    ORDER BY bm25(doc_chunks_fts), c.id
                    LIMIT ?""",
                [match, *params, candidate_limit],
            ).fetchall()

        try:
            rows = found(match)
            if not rows:
                here = self.db.conn.execute(
                    f"SELECT c.id FROM doc_chunks c JOIN doc_documents d ON d.id = c.document_id JOIN doc_roots r ON r.id = d.root_id WHERE 1{extra}", params)
                some, ids = nearest(self.db.conn, "doc_chunks_fts", query, candidate_limit, {row[0] for row in here})
                rows = sorted(found(some, f" AND c.id IN ({','.join(map(str, ids))})"), key=lambda row: ids.index(row["chunk_id"])) if ids else []
                note = FOUND_SOME if rows else ""
            for position, row in enumerate(rows):
                item = dict(row)
                chunk_id = int(item["chunk_id"])
                results[chunk_id] = {
                    "document_id": item["document_id"],
                    "path": item["path"],
                    "root": item["root_path"],
                    "source_kind": item["source_kind"],
                    "modified_at": _modified_at(item.get("mtime_ns")),
                    "indexed_at": item.get("indexed_at"),
                    "start_line": int(item["start_line"]),
                    "end_line": int(item["end_line"]),
                    "citation": citation_text(
                        item["path"], int(item["start_line"]), int(item["end_line"])
                    ),
                    "snippet": str(item["snippet"] or item["content"])[:MAX_SNIPPET_CHARS],
                    "score": 1.0 / (position + 1),
                    "matches": ["fts"],
                }
        except Exception:
            like = f"%{query.strip()}%"
            rows = self.db.conn.execute(
                f"""SELECT c.id AS chunk_id, c.document_id, c.chunk_index,
                           c.start_line, c.end_line, c.content,
                           d.path, d.source_kind, d.sha256, d.indexed_at, d.mtime_ns,
                           r.root_path
                    FROM doc_chunks c
                    JOIN doc_documents d ON d.id = c.document_id
                    JOIN doc_roots r ON r.id = d.root_id
                    WHERE c.content LIKE ?{extra}
                    ORDER BY c.id LIMIT ?""",
                [like, *params, candidate_limit],
            ).fetchall()
            for position, row in enumerate(rows):
                item = dict(row)
                chunk_id = int(item["chunk_id"])
                results[chunk_id] = {
                    "document_id": item["document_id"],
                    "path": item["path"],
                    "root": item["root_path"],
                    "source_kind": item["source_kind"],
                    "modified_at": _modified_at(item.get("mtime_ns")),
                    "indexed_at": item.get("indexed_at"),
                    "start_line": int(item["start_line"]),
                    "end_line": int(item["end_line"]),
                    "citation": citation_text(
                        item["path"], int(item["start_line"]), int(item["end_line"])
                    ),
                    "snippet": _excerpt(item["content"]),
                    "score": 1.0 / (position + 1),
                    "matches": ["fts"],
                }

        embeddings_info: dict[str, Any] = {
            "used": False,
            "model": None,
            "status": "disabled" if not use_embeddings else "not_indexed",
        }
        if use_embeddings:
            try:
                configured_model, _ = self._embeddings_settings()
                embeddings_info["model"] = configured_model
            except DocumentEmbeddingError as exc:
                embeddings_info["status"] = f"unavailable: {exc}"
                configured_model = None
            if configured_model:
                vector_clauses = ["v.model = ?"]
                vector_params: list[Any] = [configured_model]
                if root_filter is not None:
                    vector_clauses.append("r.root_path = ?")
                    vector_params.append(root_filter)
                vector_count = int(
                    self.db.conn.execute(
                        f"""SELECT COUNT(*) FROM doc_chunk_vectors v
                            JOIN doc_chunks c ON c.id = v.chunk_id
                            JOIN doc_documents d ON d.id = c.document_id
                            JOIN doc_roots r ON r.id = d.root_id
                            WHERE {' AND '.join(vector_clauses)}""",
                        vector_params,
                    ).fetchone()[0]
                )
                if vector_count:
                    try:
                        query_vectors, _ = self._embed_texts([query])
                        query_vector = query_vectors[0]
                    except DocumentEmbeddingError as exc:
                        embeddings_info["status"] = f"unavailable: {exc}"
                    else:
                        vector_rows = self.db.conn.execute(
                            f"""SELECT v.chunk_id, v.vector_json,
                                       c.document_id, c.chunk_index, c.start_line,
                                       c.end_line, c.content,
                                       d.path, d.source_kind, d.indexed_at, d.mtime_ns, r.root_path
                                FROM doc_chunk_vectors v
                                JOIN doc_chunks c ON c.id = v.chunk_id
                                JOIN doc_documents d ON d.id = c.document_id
                                JOIN doc_roots r ON r.id = d.root_id
                                WHERE {' AND '.join(vector_clauses)}""",
                            vector_params,
                        ).fetchall()
                        scored_vectors: list[tuple[float, dict[str, Any]]] = []
                        for row in vector_rows:
                            try:
                                vector = json.loads(row["vector_json"])
                            except (TypeError, json.JSONDecodeError):
                                continue
                            if not isinstance(vector, list):
                                continue
                            similarity = _cosine(query_vector, vector)
                            if similarity > 0.0:
                                scored_vectors.append((similarity, dict(row)))
                        scored_vectors.sort(key=lambda pair: pair[0], reverse=True)
                        for similarity, row in scored_vectors[:candidate_limit]:
                            chunk_id = int(row["chunk_id"])
                            existing = results.get(chunk_id)
                            if existing is None:
                                existing = {
                                    "document_id": row["document_id"],
                                    "path": row["path"],
                                    "root": row["root_path"],
                                    "source_kind": row["source_kind"],
                                    "modified_at": _modified_at(row.get("mtime_ns")),
                                    "indexed_at": row.get("indexed_at"),
                                    "start_line": int(row["start_line"]),
                                    "end_line": int(row["end_line"]),
                                    "citation": citation_text(
                                        row["path"],
                                        int(row["start_line"]),
                                        int(row["end_line"]),
                                    ),
                                    "snippet": _excerpt(row["content"]),
                                    "score": 0.0,
                                    "matches": [],
                                }
                                results[chunk_id] = existing
                            existing["score"] = round(
                                float(existing["score"]) + 0.75 * max(0.0, similarity),
                                6,
                            )
                            if "vector" not in existing["matches"]:
                                existing["matches"].append("vector")
                        embeddings_info["used"] = True
                        embeddings_info["status"] = "ok"
                else:
                    embeddings_info["status"] = "not_indexed"

        ordered = sorted(
            results.values(),
            key=lambda item: (-float(item["score"]), item["path"], item["start_line"]),
        )[:limit]
        for item in ordered:
            item["score"] = round(float(item["score"]), 6)
        return {
            "query": query,
            "limit": limit,
            "mode": "hybrid" if embeddings_info.get("used") else "fts",
            "embeddings": embeddings_info,
            **({"note": note} if note and ordered else {}),
            "results": ordered,
            "returned": len(ordered),
        }

    # ---- status/verify ---------------------------------------------------

    def status(self) -> dict[str, Any]:
        roots = self._list_roots()
        counts = {
            "roots": len(roots),
            "documents": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_documents").fetchone()[0]),
            "chunks": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunks").fetchone()[0]),
            "vectors": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunk_vectors").fetchone()[0]),
        }
        vector_models = {
            row["model"]: int(row["count"])
            for row in self.db.conn.execute(
                "SELECT model, COUNT(*) AS count FROM doc_chunk_vectors GROUP BY model ORDER BY model"
            ).fetchall()
        }
        try:
            model, provider = self._embeddings_settings()
            embeddings = {
                "configured": True,
                "model": model,
                "provider_id": provider.id,
                "base_url": provider.base_url,
                "local_only": True,
                "vector_models": vector_models,
            }
        except DocumentEmbeddingError as exc:
            embeddings = {
                "configured": False,
                "model": None,
                "detail": str(exc),
                "vector_models": vector_models,
            }
        return {
            **counts,
            "fts_rows": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunks_fts").fetchone()[0]),
            "embeddings": embeddings,
            "roots": roots,
        }

    def verify(self) -> dict[str, Any]:
        errors: list[dict[str, str]] = []
        chunks_count = int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunks").fetchone()[0])
        fts_count = int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunks_fts").fetchone()[0])
        if chunks_count != fts_count:
            errors.append(
                {
                    "code": "document_fts_inconsistent",
                    "message": f"doc_chunks={chunks_count} but doc_chunks_fts={fts_count}",
                }
            )
        bad_chunks = self.db.conn.execute(
            """SELECT COUNT(*) FROM doc_chunks
               WHERE start_line < 1 OR end_line < start_line
                  OR char_count != length(content) OR content = ''"""
        ).fetchone()[0]
        if int(bad_chunks):
            errors.append(
                {
                    "code": "document_chunk_invalid",
                    "message": f"{many(bad_chunks, 'document chunk')} have invalid line ranges/counts",
                }
            )
        bad_vectors = 0
        for row in self.db.conn.execute(
            "SELECT chunk_id, model, dim, vector_json FROM doc_chunk_vectors"
        ).fetchall():
            try:
                vector = json.loads(row["vector_json"])
            except (TypeError, json.JSONDecodeError):
                bad_vectors += 1
                continue
            if (
                not isinstance(vector, list)
                or len(vector) != int(row["dim"])
                or not vector
                or not all(isinstance(v, (int, float)) for v in vector)
                or not row["model"]
            ):
                bad_vectors += 1
        if bad_vectors:
            errors.append(
                {
                    "code": "document_vectors_invalid",
                    "message": f"{many(bad_vectors, 'document embedding vector')} are invalid",
                }
            )
        missing_docs = self.db.conn.execute(
            """SELECT COUNT(*) FROM doc_documents d
               WHERE NOT EXISTS (SELECT 1 FROM doc_roots r WHERE r.id = d.root_id)"""
        ).fetchone()[0]
        if int(missing_docs):
            errors.append(
                {
                    "code": "document_orphans",
                    "message": f"{many(missing_docs, 'document')} reference missing roots",
                }
            )
        docs_count = int(self.db.conn.execute("SELECT COUNT(*) FROM doc_documents").fetchone()[0])
        vectors_count = int(self.db.conn.execute("SELECT COUNT(*) FROM doc_chunk_vectors").fetchone()[0])
        return {
            "ok": not errors,
            "errors": errors,
            "summary": {
                "roots": int(self.db.conn.execute("SELECT COUNT(*) FROM doc_roots").fetchone()[0]),
                "documents": docs_count,
                "chunks": chunks_count,
                "fts_rows": fts_count,
                "vectors": vectors_count,
            },
        }
