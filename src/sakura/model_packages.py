"""Fail-closed local model package verification and proof cache.

Package metadata (license + declared GGUF/shard/projector SHA-256 and byte sizes) is
authoritative in config.toml. `verify` reads declared local package files, checks exact
sizes and digests, and stores a proof in the owner-only SQLite DB bound to current file
fingerprints. Runtime checks never re-hash model files: they accept only a cached proof
whose package metadata and current file fingerprints still match, otherwise model use is
refused with a clear instruction to run `sakura models verify`.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

from .config import Config, ModelEntry, ProviderConfig
from .db import Database, utc_now
from .plural import many

CHUNK_SIZE = 1024 * 1024


class ModelPackageError(RuntimeError):
    pass


class ModelPackageVerificationError(ModelPackageError):
    def __init__(self, message: str, *, result: dict[str, Any] | None = None):
        super().__init__(message)
        self.result = result or {}
        self.status = self.result.get("status")
        self.package_digest = self.result.get("package_digest")
        self.license = self.result.get("license")
        self.catalog_entry = self.result.get("catalog_entry")


def _canonical_json(payload: Any) -> str:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _expected_metadata(
    model: str,
    license_value: str,
    package_files: tuple[Any, ...],
) -> dict[str, Any]:
    files = sorted(
        (
            {
                "path": item.path,
                "role": item.role,
                "sha256": item.sha256,
                "size_bytes": int(item.size_bytes),
            }
            for item in package_files
        ),
        key=lambda item: item["path"],
    )
    return {"model": model, "license": license_value, "files": files}


def _package_digest(metadata: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(metadata).encode("utf-8")).hexdigest()


def _fingerprint(st: os.stat_result) -> dict[str, int]:
    return {
        "dev": int(st.st_dev),
        "ino": int(st.st_ino),
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "ctime_ns": int(st.st_ctime_ns),
    }


def _hash_file(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode):
                return {
                    "sha256": None,
                    "size_bytes": None,
                    "fingerprint": None,
                    "error": "not a regular file",
                }
            digest = hashlib.sha256()
            total = 0
            while True:
                chunk = handle.read(CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
            after = os.fstat(handle.fileno())
    except OSError as exc:
        return {
            "sha256": None,
            "size_bytes": None,
            "fingerprint": None,
            "error": str(exc),
        }
    fingerprint_before = _fingerprint(before)
    fingerprint_after = _fingerprint(after)
    if (
        total != before.st_size
        or total != after.st_size
        or fingerprint_before != fingerprint_after
    ):
        return {
            "sha256": None,
            "size_bytes": total,
            "fingerprint": fingerprint_after,
            "error": "file changed while reading",
        }
    return {
        "sha256": digest.hexdigest(),
        "size_bytes": total,
        "fingerprint": fingerprint_after,
        "error": None,
    }


class ModelPackages:
    def __init__(self, config: Config, db: Database):
        self.config = config
        self.db = db

    # ------------------------------------------------------------------
    # package descriptors and cache inspection

    def _describe(
        self,
        entry: ModelEntry,
        provider_config: ProviderConfig,
        *,
        role: str | None = None,
    ) -> dict[str, Any]:
        raw_model_path = entry.model_path or provider_config.model_path
        applicable = bool(
            raw_model_path
            and str(raw_model_path).strip()
            and provider_config.locality != "cloud"
        )
        base: dict[str, Any] = {
            "role": role,
            "catalog_entry": entry.name,
            "model": entry.model,
            "provider_id": provider_config.id,
            "locality": provider_config.locality,
            "applicable": applicable,
            "model_path": None,
            "license": (entry.license or "").strip() or None,
            "package_digest": None,
            "missing_metadata": [],
            "expected_meta": None,
            "expected_files": [],
        }
        if not applicable:
            return base
        primary = Path(str(raw_model_path)).expanduser().resolve(strict=False)
        base_dir = primary.parent
        base["model_path"] = str(primary)
        missing: list[str] = []
        if not base["license"]:
            missing.append("license")
        package_files = tuple(entry.package_files or ())
        if not package_files:
            missing.append("package_files")
        expected_files: list[dict[str, Any]] = []
        primary_listed = False
        for item in package_files:
            file_path = base_dir / item.path
            if file_path.resolve(strict=False) == primary:
                primary_listed = True
            expected_files.append(
                {
                    "path": item.path,
                    "role": item.role,
                    "sha256": item.sha256,
                    "size_bytes": int(item.size_bytes),
                    "absolute_path": str(file_path),
                }
            )
        if package_files and not primary_listed:
            missing.append("primary model_path in package_files")
        base["missing_metadata"] = missing
        base["expected_files"] = expected_files
        if not missing:
            metadata = _expected_metadata(entry.model, base["license"], package_files)
            base["expected_meta"] = metadata
            base["package_digest"] = _package_digest(metadata)
        return base

    def describe_entry(
        self,
        entry: ModelEntry,
        provider_config: ProviderConfig | None = None,
        *,
        role: str | None = None,
    ) -> dict[str, Any]:
        provider = provider_config
        if provider is None:
            provider = self.config.providers.get(entry.provider)
        if provider is None:
            raise ModelPackageError(
                f"catalog entry {entry.name!r} references unknown provider {entry.provider!r}"
            )
        return self._describe(entry, provider, role=role)

    def describe_role(self, role: str) -> dict[str, Any]:
        if role not in self.config.roles:
            raise ModelPackageError(f"model role {role!r} is not configured")
        category = self.config.roles.get(role)
        if not category:
            return {
                "role": role,
                "catalog_entry": None,
                "model": None,
                "provider_id": None,
                "locality": None,
                "applicable": False,
                "model_path": None,
                "license": None,
                "package_digest": None,
                "missing_metadata": [],
                "expected_meta": None,
                "expected_files": [],
            }
        entry = self.config.catalog.get(category)
        if entry is None:
            raise ModelPackageError(
                f"role {role!r} references unknown catalog entry {category!r}"
            )
        provider = self.config.providers.get(entry.provider)
        if provider is None:
            raise ModelPackageError(
                f"catalog entry {entry.name!r} references unknown provider {entry.provider!r}"
            )
        return self._describe(entry, provider, role=role)

    def _load_cache(self, catalog_entry: str) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM model_package_verifications WHERE catalog_entry = ?",
            (catalog_entry,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        try:
            item["expected"] = json.loads(item["expected_json"])
            item["files"] = json.loads(item["files_json"])
            if not isinstance(item["expected"], dict) or not isinstance(item["files"], list):
                raise ValueError("cache payload is not an object/list")
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            return {"invalid": True, "error": f"invalid verification cache: {exc}", "row": item}
        return item

    def _inspect_descriptor(self, descriptor: dict[str, Any]) -> dict[str, Any]:
        base: dict[str, Any] = {
            "role": descriptor.get("role"),
            "catalog_entry": descriptor.get("catalog_entry"),
            "model": descriptor.get("model"),
            "provider_id": descriptor.get("provider_id"),
            "locality": descriptor.get("locality"),
            "applicable": bool(descriptor.get("applicable")),
            "metadata_complete": False,
            "missing_metadata": list(descriptor.get("missing_metadata") or []),
            "model_path": descriptor.get("model_path"),
            "license": descriptor.get("license"),
            "package_digest": descriptor.get("package_digest"),
            "status": "not_applicable",
            "ok": True,
            "verified": False,
            "verified_at": None,
            "checked_at": None,
            "error": None,
            "expected_files": list(descriptor.get("expected_files") or []),
            "files": [],
        }
        if not descriptor.get("applicable"):
            return base
        missing = base["missing_metadata"]
        if missing:
            base.update(
                {
                    "status": "metadata_incomplete",
                    "ok": False,
                    "error": (
                        "model package metadata incomplete: missing "
                        + ", ".join(missing)
                    ),
                }
            )
            return base
        base["metadata_complete"] = True
        current_fingerprints: dict[str, dict[str, int]] = {}
        missing_files: list[tuple[Path, str]] = []
        for expected in base["expected_files"]:
            path = Path(expected["absolute_path"])
            try:
                st = path.stat()
                if not stat.S_ISREG(st.st_mode):
                    raise OSError("not a regular file")
            except OSError as exc:
                missing_files.append((path, "" if isinstance(exc, FileNotFoundError) else f" ({exc.strerror or exc})"))
                continue
            current_fingerprints[expected["path"]] = _fingerprint(st)
        if missing_files:
            base.update(
                {
                    "status": "missing",
                    "ok": False,
                    "error": f"the language model is not complete: {len(missing_files)} of {many(len(base['expected_files']), 'file')} cannot be read in {missing_files[0][0].parent}: " + ", ".join(f"{path.name}{why}" for path, why in missing_files),
                }
            )
            return base

        cached = self._load_cache(descriptor["catalog_entry"])
        if cached is None:
            base.update(
                {
                    "status": "unverified",
                    "ok": False,
                    "error": (
                        "model package is not verified; run: sakura models verify "
                        + (str(descriptor.get("role")) if descriptor.get("role") else str(descriptor["catalog_entry"]))
                    ),
                }
            )
            return base
        if cached.get("invalid"):
            base.update(
                {
                    "status": "cache_invalid",
                    "ok": False,
                    "error": cached.get("error") or "invalid verification cache",
                }
            )
            return base
        if cached.get("package_digest") != descriptor["package_digest"]:
            base.update(
                {
                    "status": "metadata_changed",
                    "ok": False,
                    "error": (
                        "model package metadata changed since verification; run: "
                        "sakura models verify "
                        + (str(descriptor.get("role")) if descriptor.get("role") else str(descriptor["catalog_entry"]))
                    ),
                }
            )
            return base
        cached_files = cached["files"]
        base["files"] = cached_files
        base["verified_at"] = cached.get("verified_at")
        base["checked_at"] = cached.get("checked_at")
        if cached.get("status") == "failed":
            base.update(
                {
                    "status": "failed",
                    "ok": False,
                    "error": cached.get("error") or "model package verification failed",
                }
            )
            return base
        if cached.get("status") != "verified":
            base.update(
                {
                    "status": "cache_invalid",
                    "ok": False,
                    "error": f"unknown verification cache status: {cached.get('status')!r}",
                }
            )
            return base
        by_path: dict[str, dict[str, Any]] = {}
        for item in cached_files:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                base.update(
                    {
                        "status": "cache_invalid",
                        "ok": False,
                        "error": "verification cache file entries are malformed",
                    }
                )
                return base
            by_path[item["path"]] = item
        stale_files: list[str] = []
        for expected in base["expected_files"]:
            cached_file = by_path.get(expected["path"])
            if cached_file is None:
                stale_files.append(f"{expected['path']} (not in cache)")
                continue
            if cached_file.get("absolute_path") != expected["absolute_path"]:
                stale_files.append(f"{expected['path']} (path changed)")
                continue
            fingerprint = cached_file.get("fingerprint")
            if not isinstance(fingerprint, dict) or fingerprint != current_fingerprints.get(
                expected["path"]
            ):
                stale_files.append(f"{expected['path']} (fingerprint changed)")
        if stale_files:
            base.update(
                {
                    "status": "stale",
                    "ok": False,
                    "error": (
                        "model package file fingerprints changed since verification: "
                        + "; ".join(stale_files)
                        + "; run: sakura models verify "
                        + (str(descriptor.get("role")) if descriptor.get("role") else str(descriptor["catalog_entry"]))
                    ),
                }
            )
            return base
        base.update({"status": "verified", "ok": True, "verified": True})
        return base

    def inspect_entry(
        self,
        entry: ModelEntry,
        provider_config: ProviderConfig | None = None,
        *,
        role: str | None = None,
    ) -> dict[str, Any]:
        return self._inspect_descriptor(
            self.describe_entry(entry, provider_config, role=role)
        )

    def inspect_role(self, role: str) -> dict[str, Any]:
        return self._inspect_descriptor(self.describe_role(role))

    def inspect_catalog_entry(self, catalog_entry: str, *, role: str | None = None) -> dict[str, Any]:
        entry = self.config.catalog.get(catalog_entry)
        if entry is None:
            raise ModelPackageError(f"unknown catalog entry: {catalog_entry!r}")
        return self._inspect_descriptor(self.describe_entry(entry, role=role))

    # ------------------------------------------------------------------
    # verification (hashing) and cache writes

    def _save_cache(self, result: dict[str, Any], expected_meta: dict[str, Any]) -> None:
        self.db.conn.execute(
            """INSERT OR REPLACE INTO model_package_verifications(
                   catalog_entry, status, package_digest, license, expected_json,
                   files_json, error, verified_at, checked_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                result["catalog_entry"],
                result["status"],
                result.get("package_digest"),
                result.get("license"),
                _canonical_json(expected_meta),
                json.dumps(result.get("files") or [], ensure_ascii=False),
                result.get("error"),
                result.get("verified_at"),
                result.get("checked_at") or utc_now(),
            ),
        )
        self.db.conn.commit()

    def _verify_descriptor(self, descriptor: dict[str, Any]) -> dict[str, Any]:
        if not descriptor.get("applicable"):
            return self._inspect_descriptor(descriptor)
        missing = list(descriptor.get("missing_metadata") or [])
        if missing:
            return {
                "role": descriptor.get("role"),
                "catalog_entry": descriptor.get("catalog_entry"),
                "model": descriptor.get("model"),
                "provider_id": descriptor.get("provider_id"),
                "locality": descriptor.get("locality"),
                "applicable": True,
                "metadata_complete": False,
                "missing_metadata": missing,
                "model_path": descriptor.get("model_path"),
                "license": descriptor.get("license"),
                "package_digest": descriptor.get("package_digest"),
                "status": "metadata_incomplete",
                "ok": False,
                "verified": False,
                "verified_at": None,
                "checked_at": None,
                "error": "model package metadata incomplete: missing " + ", ".join(missing),
                "expected_files": list(descriptor.get("expected_files") or []),
                "files": [],
                "cache_written": False,
            }
        observed: list[dict[str, Any]] = []
        errors: list[str] = []
        for expected in descriptor["expected_files"]:
            actual = _hash_file(Path(expected["absolute_path"]))
            file_error = actual.get("error")
            actual_sha = actual.get("sha256")
            actual_size = actual.get("size_bytes")
            if file_error is None:
                problems: list[str] = []
                if actual_size != expected["size_bytes"]:
                    problems.append(
                        f"size mismatch (expected {expected['size_bytes']}, got {actual_size})"
                    )
                if actual_sha != expected["sha256"]:
                    problems.append(
                        f"sha256 mismatch (expected {expected['sha256']}, got {actual_sha})"
                    )
                if problems:
                    file_error = "; ".join(problems)
            ok = file_error is None
            record = {
                "path": expected["path"],
                "role": expected["role"],
                "absolute_path": expected["absolute_path"],
                "expected_sha256": expected["sha256"],
                "expected_size_bytes": expected["size_bytes"],
                "sha256": actual_sha,
                "size_bytes": actual_size,
                "fingerprint": actual.get("fingerprint"),
                "ok": ok,
                "error": file_error,
            }
            observed.append(record)
            if not ok:
                errors.append(f"{expected['path']}: {file_error}")
        checked_at = utc_now()
        status = "verified" if not errors else "failed"
        result = {
            "role": descriptor.get("role"),
            "catalog_entry": descriptor.get("catalog_entry"),
            "model": descriptor.get("model"),
            "provider_id": descriptor.get("provider_id"),
            "locality": descriptor.get("locality"),
            "applicable": True,
            "metadata_complete": True,
            "missing_metadata": [],
            "model_path": descriptor.get("model_path"),
            "license": descriptor.get("license"),
            "package_digest": descriptor.get("package_digest"),
            "status": status,
            "ok": status == "verified",
            "verified": status == "verified",
            "verified_at": checked_at if status == "verified" else None,
            "checked_at": checked_at,
            "error": None if status == "verified" else "; ".join(errors),
            "expected_files": list(descriptor.get("expected_files") or []),
            "files": observed,
            "cache_written": True,
        }
        self._save_cache(result, descriptor["expected_meta"])
        return result

    def verify_role(self, role: str) -> dict[str, Any]:
        descriptor = self.describe_role(role)
        return self._verify_descriptor(descriptor)

    def verify_catalog_entry(self, catalog_entry: str) -> dict[str, Any]:
        entry = self.config.catalog.get(catalog_entry)
        if entry is None:
            raise ModelPackageError(f"unknown catalog entry: {catalog_entry!r}")
        return self._verify_descriptor(self.describe_entry(entry))

    def _configured_categories(self) -> dict[str, str]:
        categories: dict[str, str] = {}
        for role in sorted(self.config.roles):
            category = self.config.roles.get(role)
            if not category or category in categories:
                continue
            categories[category] = role
        default_category = self.config.roles.get(self.config.default_role)
        if default_category in categories:
            categories[default_category] = self.config.default_role
        return categories

    def verify_all(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        categories = self._configured_categories()
        for name in sorted(categories):
            entry = self.config.catalog.get(name)
            if entry is None:
                continue
            provider = self.config.providers.get(entry.provider)
            if provider is None:
                continue
            descriptor = self._describe(entry, provider, role=categories[name])
            if not descriptor.get("applicable"):
                continue
            results.append(self._verify_descriptor(descriptor))
        return results

    # ------------------------------------------------------------------
    # fail-closed runtime gate and summary views

    def require_entry(
        self,
        entry: ModelEntry,
        provider_config: ProviderConfig | None = None,
        *,
        role: str | None = None,
    ) -> dict[str, Any] | None:
        descriptor = self.describe_entry(entry, provider_config, role=role)
        if not descriptor.get("applicable"):
            return None
        result = self._inspect_descriptor(descriptor)
        if result["status"] == "verified":
            return result
        subject = role or entry.name
        message = result.get("error") or f"model package {entry.name} status={result['status']}"
        if "sakura models verify" not in message:
            message += f"; run: sakura models verify {subject}"
        raise ModelPackageVerificationError(message, result=result)

    def require_role(self, role: str) -> dict[str, Any] | None:
        descriptor = self.describe_role(role)
        if not descriptor.get("applicable"):
            return None
        result = self._inspect_descriptor(descriptor)
        if result["status"] == "verified":
            return result
        message = result.get("error") or (
            f"model package {descriptor['catalog_entry']} status={result['status']}"
        )
        if "sakura models verify" not in message:
            message += f"; run: sakura models verify {role}"
        raise ModelPackageVerificationError(message, result=result)

    def summary(self) -> dict[str, Any]:
        packages: dict[str, Any] = {}
        categories = self._configured_categories()
        for name in sorted(categories):
            entry = self.config.catalog.get(name)
            if entry is None:
                continue
            provider = self.config.providers.get(entry.provider)
            if provider is None:
                continue
            descriptor = self._describe(entry, provider, role=categories[name])
            if not descriptor.get("applicable"):
                continue
            packages[name] = self._inspect_descriptor(descriptor)
        return packages
