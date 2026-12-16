"""Upload the normalized custom MIDI library to private S3 without overwrites."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import mimetypes
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from piano_coach.midi_crawler import load_env_file, make_s3_client, safe_aws_error

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CUSTOM_ROOT = PROJECT_ROOT / "data" / "crawler" / "custom"
LOG_PATH = PROJECT_ROOT / "data" / "push_s3_log.json"
BUCKET = "piano-midi"
MAX_WORKERS = 4
BATCH_SIZE = MAX_WORKERS * 4


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _load_log() -> dict[str, Any]:
    if not LOG_PATH.exists():
        return {
            "version": 1,
            "bucket": BUCKET,
            "source_dir": str(CUSTOM_ROOT.relative_to(PROJECT_ROOT)),
            "s3_prefix": "",
            "successful_uploads": [],
            "errors": [],
        }
    try:
        data = json.loads(LOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"S3 log is not readable: {LOG_PATH}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("successful_uploads"), list):
        raise RuntimeError(f"S3 log has an invalid structure: {LOG_PATH}")
    if data.get("bucket") not in (None, BUCKET):
        raise RuntimeError("Existing S3 log belongs to a different bucket.")
    data.setdefault("errors", [])
    data["bucket"] = BUCKET
    return data


def _save_log(data: dict[str, Any]) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = _now()
    temporary = LOG_PATH.with_suffix(LOG_PATH.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, LOG_PATH)


def _manifest_by_local_path() -> dict[str, list[dict[str, str]]]:
    import csv

    path = PROJECT_ROOT / "data" / "crawler" / "custom_manifest.csv"
    result: dict[str, list[dict[str, str]]] = {}
    if not path.exists():
        return result
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            local_path = row.get("midi_file", "")
            if local_path:
                result.setdefault(local_path, []).append(row)
    return result


def _inventory() -> list[dict[str, Any]]:
    if not CUSTOM_ROOT.is_dir():
        raise RuntimeError(f"Custom library directory is missing: {CUSTOM_ROOT}")
    manifest = _manifest_by_local_path()
    files: list[dict[str, Any]] = []
    root = CUSTOM_ROOT.resolve()
    for path in sorted(CUSTOM_ROOT.rglob("*")):
        if not path.is_file() or path.name == ".DS_Store":
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise RuntimeError(f"Refusing to upload a path outside custom/: {path}")
        relative = path.relative_to(CUSTOM_ROOT).as_posix()
        local_relative = path.relative_to(PROJECT_ROOT).as_posix()
        body = path.read_bytes()
        source_rows = manifest.get(local_relative, [])
        first = source_rows[0] if source_rows else {}
        files.append(
            {
                "path": path,
                "local_path": local_relative,
                "key": relative,
                "sha256": hashlib.sha256(body).hexdigest(),
                "size_bytes": len(body),
                "content_type": mimetypes.guess_type(path.name)[0]
                or ("audio/midi" if path.suffix.casefold() == ".midi" else "application/octet-stream"),
                "source_dataset": first.get("source_dataset", "dataset metadata"),
                "source_url": first.get("source_url", ""),
                "license": first.get("license", "See _metadata/asap-dataset/LICENSE.md"),
                "source_count": len(source_rows),
            }
        )
    return files


def _head(s3, key: str) -> tuple[str, str | None]:
    """Return (state, sha256): state is missing, denied, or occupied."""
    try:
        response = s3.head_object(Bucket=BUCKET, Key=key)
    except Exception as exc:
        response_data = getattr(exc, "response", {}) or {}
        error = response_data.get("Error", {})
        status = response_data.get("ResponseMetadata", {}).get("HTTPStatusCode")
        code = str(error.get("Code", ""))
        if code in {"404", "NoSuchKey", "NotFound"} or status == 404:
            return "missing", None
        if code in {"403", "AccessDenied"} or status == 403:
            return "denied", None
        raise
    return "occupied", response.get("Metadata", {}).get("sha256")


def _put_one(s3, item: dict[str, Any]) -> dict[str, Any]:
    digest = item["sha256"]
    base_key = item["key"]
    head_state, remote_digest = _head(s3, base_key)
    if head_state == "occupied" and remote_digest == digest:
        return {"status": "already_present", "s3_key": base_key}

    keys = [base_key]
    if head_state == "occupied":
        keys = []
    suffix = Path(base_key).suffix
    stem = base_key[: -len(suffix)] if suffix else base_key
    keys.extend(f"{stem}_{digest[:width]}{suffix}" for width in (12, 20, 64))

    body = item["path"].read_bytes()
    for key in keys:
        if head_state != "denied" or key != base_key:
            state, remote_digest = _head(s3, key)
            if state == "occupied" and remote_digest == digest:
                return {"status": "already_present", "s3_key": key}
            if state == "occupied":
                continue
        metadata = {
            "sha256": digest,
            "source-dataset": str(item["source_dataset"])[:200],
            "license": str(item["license"])[:200],
        }
        if item["source_url"]:
            metadata["source-url"] = str(item["source_url"])[:1500]
        if item["source_count"]:
            metadata["provenance-count"] = str(item["source_count"])
        try:
            s3.put_object(
                Bucket=BUCKET,
                Key=key,
                Body=body,
                ContentType=item["content_type"],
                Metadata=metadata,
                IfNoneMatch="*",
            )
        except Exception as exc:
            response_data = getattr(exc, "response", {}) or {}
            error = response_data.get("Error", {})
            status = response_data.get("ResponseMetadata", {}).get("HTTPStatusCode")
            code = str(error.get("Code", ""))
            if code in {"PreconditionFailed", "412", "ConditionalRequestConflict", "409"} or status in {
                409,
                412,
            }:
                continue
            raise
        return {"status": "uploaded", "s3_key": key}
    return {"status": "already_present_by_hash_key", "s3_key": keys[-1]}


def run_upload() -> int:
    files = _inventory()
    state = _load_log()
    env = load_env_file(PROJECT_ROOT / ".env")
    s3, region = make_s3_client(env)
    state.update(
        {
            "region": region,
            "started_at": state.get("started_at", _now()),
            "inventory_count": len(files),
        }
    )
    _save_log(state)
    print(f"S3 upload: {len(files)} file(s), bucket={BUCKET}, region={region}; credentials hidden.")

    old = state["successful_uploads"]
    successful_by_identity = {
        (entry.get("local_path"), entry.get("sha256"), entry.get("s3_key")): entry for entry in old
    }
    errors: list[dict[str, str]] = []
    uploaded = 0
    already_present = 0
    stop_for_access_denied = False

    for start in range(0, len(files), BATCH_SIZE):
        batch = files[start : start + BATCH_SIZE]
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {pool.submit(_put_one, s3, item): item for item in batch}
            for future in concurrent.futures.as_completed(futures):
                item = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    code, http_status = safe_aws_error(exc)
                    errors.append(
                        {
                            "local_path": item["local_path"],
                            "s3_key": item["key"],
                            "error_code": code,
                            "http_status": http_status,
                        }
                    )
                    if code in {"AccessDenied", "403"} or http_status == "403":
                        stop_for_access_denied = True
                    continue

                if result["status"] == "uploaded":
                    uploaded += 1
                else:
                    already_present += 1
                record = {
                    "local_path": item["local_path"],
                    "s3_key": result["s3_key"],
                    "sha256": item["sha256"],
                    "size_bytes": item["size_bytes"],
                    "content_type": item["content_type"],
                    "source_dataset": item["source_dataset"],
                    "source_url": item["source_url"],
                    "license": item["license"],
                    "status": result["status"],
                    "logged_at": _now(),
                }
                successful_by_identity[
                    (record["local_path"], record["sha256"], record["s3_key"])
                ] = record
                state["successful_uploads"] = list(successful_by_identity.values())
                state["errors"] = errors
                state["uploaded_this_run"] = uploaded
                state["already_present_this_run"] = already_present
                _save_log(state)
        if stop_for_access_denied:
            break
        print(
            f"  processed {min(start + len(batch), len(files))}/{len(files)}; "
            f"uploaded={uploaded}, already_present={already_present}, errors={len(errors)}"
        )

    state["successful_uploads"] = list(successful_by_identity.values())
    state["errors"] = errors
    state["uploaded_this_run"] = uploaded
    state["already_present_this_run"] = already_present
    state["failed_this_run"] = len(errors)
    state["completed_at"] = _now() if not stop_for_access_denied and not errors else None
    _save_log(state)
    print(
        f"S3 result: uploaded={uploaded}, already_present={already_present}, failed={len(errors)}; "
        f"log={LOG_PATH.relative_to(PROJECT_ROOT)}"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run_upload())
    except Exception as exc:
        code, status = safe_aws_error(exc)
        print(
            f"S3 upload could not start: code={code} http={status or 'n/a'}; "
            "credentials and request details hidden.",
            file=sys.stderr,
        )
        raise SystemExit(1)
