"""License-aware piano MIDI crawler for Mutopia and private S3 storage.

The crawler deliberately downloads only MIDI files whose individual Mutopia
piece page declares Public Domain, CC BY, or CC BY-SA. Other candidate sources
are not enabled until their file-level redistribution terms are verified.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.robotparser
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import mido
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CHECKPOINT_PATH = PROJECT_ROOT / "his.json"
DATA_ROOT = PROJECT_ROOT / "data" / "crawler"
MUTOPIA_ORIGIN = "https://www.mutopiaproject.org"
MUTOPIA_CATALOG = f"{MUTOPIA_ORIGIN}/piece-list.html"
MUTOPIA_LICENSE = f"{MUTOPIA_ORIGIN}/legal.html"
USER_AGENT = "PianoCoachMidiCrawler/1.0 (respectful public-domain MIDI index)"
MAX_MIDI_SIZE = 32 * 1024 * 1024
MAX_ARCHIVE_SIZE = 32 * 1024 * 1024
REQUEST_INTERVAL_SECONDS = 2.0

# Seeds are public Mutopia piece records verified manually against their own
# pages. Catalog discovery adds new entries only when titles match a priority.
SEED_PIECES = {
    "canon in d": "1700",
    "prelude in c major": "5",  # Bach, Well-Tempered Clavier I BWV 846
    "passacaglia": "741",  # Bach BWV 582, public-domain organ source
}
PRIORITY_SONGS = [
    "Hungarian Sonata",
    "Canon in D",
    "Prelude in C Major",
    "Passacaglia",
    "Waltz in A Minor",
]


def slugify(value: str) -> str:
    """Normalize an artist/title for stable local and S3 object names."""
    value = value.casefold().strip()
    value = value.replace("♯", " sharp ").replace("♭", " flat ")
    value = value.encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_") or "unknown"


def normalize_search(value: str) -> str:
    value = value.casefold().replace("♯", " sharp ").replace("♭", " flat ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_env_file(path: Path) -> dict[str, str]:
    """Read only expected crawler variables; never print or log their values."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key in {
            "piano_midi_access_key",
            "piano_midi_secret_key",
            "piano_midi_default_region",
        }:
            values[key] = value.strip().strip("\"'")
    return values


def checkpoint_load(path: Path = CHECKPOINT_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "records": []}
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"Checkpoint không đọc được: {path}") from exc
    if isinstance(saved, list):  # migrate the original songName/author/link list
        return {"version": 1, "records": saved}
    if not isinstance(saved, dict) or not isinstance(saved.get("records"), list):
        raise RuntimeError(f"Cấu trúc checkpoint không hợp lệ: {path}")
    return saved


def checkpoint_save(state: dict[str, Any], path: Path = CHECKPOINT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


@dataclass(frozen=True)
class MidiCandidate:
    song_name: str
    author: str
    piece_url: str
    midi_url: str
    instrument: str
    license_name: str
    license_url: str
    arranger: str = ""
    work_number: str = ""
    source_credit: str = ""

    @property
    def source_url(self) -> str:
        return self.piece_url


class MutopiaCrawler:
    def __init__(self, delay: float = REQUEST_INTERVAL_SECONDS) -> None:
        retry = Retry(
            total=4,
            connect=4,
            read=3,
            status=4,
            backoff_factor=1,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "HEAD"}),
            respect_retry_after_header=True,
        )
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))
        self.delay = max(0.0, delay)
        self.last_request_by_host: dict[str, float] = {}
        self.robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def _polite_get(self, url: str) -> requests.Response:
        parsed = urlparse(url)
        host = f"{parsed.scheme}://{parsed.netloc}"
        if host not in self.robots:
            robots_url = urljoin(host, "/robots.txt")
            response = self.session.get(robots_url, timeout=(10, 30))
            parser = urllib.robotparser.RobotFileParser(robots_url)
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            elif response.status_code in (401, 403):
                parser.parse(["User-agent: *", "Disallow: /"])
            else:
                # A missing robots.txt is equivalent to no published directives;
                # transient server errors are treated conservatively.
                if response.status_code >= 500:
                    raise RuntimeError(f"Không đọc được robots.txt của {host}")
                parser.parse(["User-agent: *", "Allow: /"])
            self.robots[host] = parser
        if not self.robots[host].can_fetch(USER_AGENT, url):
            raise PermissionError(f"robots.txt không cho phép tải: {url}")
        elapsed = time.monotonic() - self.last_request_by_host.get(host, 0.0)
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)
        response = self.session.get(url, timeout=(10, 60))
        response.raise_for_status()
        self.last_request_by_host[host] = time.monotonic()
        return response

    def discover(self, requested_songs: list[str]) -> tuple[list[MidiCandidate], dict[str, str]]:
        """Find matching Mutopia entries; direct seeds keep discovery resilient."""
        requested = {normalize_search(name): name for name in requested_songs}
        page = self._polite_get(MUTOPIA_CATALOG)
        soup = BeautifulSoup(page.content, "html.parser")
        matched: dict[tuple[str, str], str] = {}

        for link in soup.select('a[href*="piece-info.cgi?id="]'):
            href = urljoin(MUTOPIA_ORIGIN, link.get("href", ""))
            match = re.search(r"[?&]id=(\d+)", href)
            if not match:
                continue
            row = link.find_parent("tr")
            context = row.get_text(" ", strip=True) if row else link.get_text(" ", strip=True)
            title = normalize_search(link.get_text(" ", strip=True))
            context_norm = normalize_search(context)
            for search_name, display_name in requested.items():
                if _catalog_match(search_name, title, context_norm):
                    matched[(display_name, match.group(1))] = href

        for display_name, piece_id in SEED_PIECES.items():
            normalized = normalize_search(display_name)
            if normalized in requested:
                matched.setdefault(
                    (requested[normalized], piece_id),
                    f"{MUTOPIA_ORIGIN}/cgibin/piece-info.cgi?id={piece_id}",
                )

        candidates: list[MidiCandidate] = []
        reasons: dict[str, str] = {}
        for display_name in requested_songs:
            urls = [url for (name, _), url in matched.items() if name == display_name]
            if not urls:
                reasons[display_name] = "Không tìm thấy mục trùng tên trong catalog Mutopia."
            for piece_url in urls:
                try:
                    candidate = self.inspect_piece(piece_url)
                except PermissionError as exc:
                    reasons[display_name] = str(exc)
                    continue
                except Exception as exc:  # persisted and reported; continue the batch
                    reasons[display_name] = f"Lỗi đọc metadata Mutopia ({type(exc).__name__})."
                    continue
                if candidate is None:
                    reasons[display_name] = "Trang này không có MIDI tải trực tiếp."
                    continue
                candidates.append(candidate)
        song_order = {name: index for index, name in enumerate(requested_songs)}
        candidates.sort(
            key=lambda item: (
                song_order.get(_requested_title(item.song_name, requested), len(song_order)),
                "piano" not in item.instrument.casefold(),
            )
        )
        return candidates, reasons

    def inspect_piece(self, piece_url: str) -> MidiCandidate | None:
        response = self._polite_get(piece_url)
        soup = BeautifulSoup(response.content, "html.parser")
        page_text = soup.get_text(" ", strip=True)
        title_node = soup.find("h2")
        author_node = soup.find("h4")
        if not title_node or not author_node:
            return None
        song_name = title_node.get_text(" ", strip=True)
        author_text = author_node.get_text(" ", strip=True)
        author = re.sub(r"^by\s+", "", author_text, flags=re.I).strip()
        author = re.sub(r"\s*\(\d{3,4}[^)]*\)\s*$", "", author).strip()

        copyright_match = re.search(
            r"Copyright:\s*(.{1,100}?)(?:\s+Last updated:|\s+Music ID Number:)",
            page_text,
            flags=re.I,
        )
        license_name = copyright_match.group(1).strip() if copyright_match else ""
        license_url = ""
        if copyright_match:
            nearby = soup.find(string=re.compile(r"Copyright:", re.I))
            container = nearby.parent if nearby else soup
            license_link = container.find("a", href=True)
            if license_link:
                license_url = urljoin(piece_url, license_link["href"])
        if not is_redistributable_license(license_name):
            reason = license_name or "không khai báo"
            raise PermissionError(
                f"Bỏ qua {song_name}: không có license được allowlist ({reason})."
            )

        source_match = re.search(
            r"Source:\s*(.+?)(?:\s+Copyright:|\s+Last updated:)",
            page_text,
            flags=re.I,
        )
        source_credit = source_match.group(1).strip() if source_match else ""
        instrument_match = re.search(r"Instrument\(s\):\s*(.+?)(?:\s+Style:|\s+Opus:)", page_text)
        instrument = instrument_match.group(1).strip() if instrument_match else "unknown"
        work_match = re.search(
            r"Opus:\s*(.+?)(?:\s+\|\s+Date of composition:|\s+Date of composition:)", page_text
        )
        work_number = work_match.group(1).strip() if work_match else ""
        arranger_match = re.search(
            r"Arranger\(s\):\s*(.+?)(?:\s+Opus:|\s+Date of composition:)", page_text
        )
        arranger = arranger_match.group(1).strip() if arranger_match else ""

        midi_link = next(
            (
                link
                for link in soup.find_all("a", href=True)
                if "midi" in link.get_text(" ", strip=True).casefold()
                and re.search(r"\.(?:mid|midi|zip)(?:$|[?#])", link["href"], re.I)
            ),
            None,
        )
        if midi_link is None:
            return None
        midi_url = urljoin(piece_url, midi_link["href"])
        return MidiCandidate(
            song_name=song_name,
            author=author,
            piece_url=piece_url,
            midi_url=midi_url,
            instrument=instrument,
            license_name=license_name,
            license_url=license_url or MUTOPIA_LICENSE,
            arranger=arranger,
            work_number=work_number,
            source_credit=source_credit,
        )

    def download(self, url: str) -> list[tuple[str, bytes]]:
        response = self._polite_get(url)
        content = response.content
        if len(content) > MAX_ARCHIVE_SIZE:
            raise ValueError("MIDI source exceeds size limit.")
        if zipfile.is_zipfile(io.BytesIO(content)):
            results: list[tuple[str, bytes]] = []
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                for info in archive.infolist():
                    if info.is_dir() or not info.filename.casefold().endswith((".mid", ".midi")):
                        continue
                    if info.file_size > MAX_MIDI_SIZE:
                        continue
                    with archive.open(info) as midi_file:
                        data = midi_file.read(MAX_MIDI_SIZE + 1)
                    if len(data) <= MAX_MIDI_SIZE:
                        results.append((Path(info.filename).name, data))
            if not results:
                raise ValueError("ZIP nguồn không có MIDI hợp lệ theo giới hạn kích thước.")
            return results
        if len(content) > MAX_MIDI_SIZE:
            raise ValueError("MIDI source exceeds size limit.")
        return [(Path(urlparse(url).path).name or "piece.mid", content)]


def _requested_title(source_title: str, requested: dict[str, str]) -> str:
    normalized = normalize_search(source_title)
    for search_name, display_name in requested.items():
        if _catalog_match(search_name, normalized, normalized):
            return display_name
        if search_name == "prelude in c major" and "praeludium i" in normalized:
            return display_name
    return ""


def _catalog_match(requested: str, title: str, context: str) -> bool:
    if requested == "prelude in c major":
        return "bwv 846" in context and "praeludium i" in title and "guitar" not in context
    if requested == "waltz in a minor":
        return title in {
            "waltz in a minor",
            "valse in a minor",
            "walzer a moll",
            "walzer in a minor",
        }
    if requested == "hungarian sonata":
        return title == "hungarian sonata"
    return title == requested


def is_redistributable_license(value: str) -> bool:
    normalized = normalize_search(value)
    if "public domain" in normalized:
        return True
    if (
        "non commercial" in normalized
        or "noncommercial" in normalized
        or "no derivatives" in normalized
    ):
        return False
    return normalized.startswith("creative commons attribution")


def validate_midi(data: bytes) -> tuple[bool, int, int, str]:
    """Return validity, tracks, note-ons, detected GM instrument classes."""
    if len(data) < 14 or len(data) > MAX_MIDI_SIZE or not data.startswith(b"MThd"):
        return False, 0, 0, ""
    try:
        midi = mido.MidiFile(file=io.BytesIO(data), clip=False)
    except (EOFError, OSError, ValueError, KeyError, IndexError):
        return False, 0, 0, ""
    note_ons = 0
    programs: list[int] = []
    for track in midi.tracks:
        for message in track:
            if message.type == "note_on" and message.velocity > 0:
                note_ons += 1
            elif message.type == "program_change":
                programs.append(message.program)
    instrument = "piano" if any(program <= 7 for program in programs) else "unspecified"
    return bool(midi.tracks) and note_ons > 0, len(midi.tracks), note_ons, instrument


def choose_s3_key(candidate: MidiCandidate, digest: str, remote_digest: Any) -> str:
    song = slugify(candidate.song_name)
    author = slugify(candidate.author)
    base = f"{song}.{author}/{song}.midi"
    base_digest = remote_digest(base)
    if base_digest is None or base_digest == digest:
        return base
    for width in (12, 20, 64):
        hashed = f"{song}.{author}/{song}_{digest[:width]}.midi"
        current_digest = remote_digest(hashed)
        if current_digest is None or current_digest == digest:
            return hashed
    raise RuntimeError("Không tạo được tên S3 không trùng.")


def safe_aws_error(exc: Exception) -> tuple[str, str]:
    response = getattr(exc, "response", {}) or {}
    error = response.get("Error", {})
    code = str(error.get("Code", type(exc).__name__))[:80]
    status = str(response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))[:4]
    return code, status


def make_s3_client(env: dict[str, str]):
    access_key = env.get("piano_midi_access_key") or os.getenv("piano_midi_access_key")
    secret_key = env.get("piano_midi_secret_key") or os.getenv("piano_midi_secret_key")
    region = (
        env.get("piano_midi_default_region")
        or os.getenv("piano_midi_default_region")
        or "us-east-1"
    )
    if not access_key or not secret_key:
        raise RuntimeError("Thiếu AWS credentials trong .env; giá trị không được in ra log.")
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("Cài dependencies crawler trước: pip install -e '.[crawler]'") from exc
    session = boto3.Session(
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
    )
    session.client("sts").get_caller_identity()
    return session.client("s3"), region


def upload_no_overwrite(s3, bucket: str, key: str, data: bytes, metadata: dict[str, str]) -> str:
    """Use conditional S3 PUT; never replace an existing object."""
    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=data,
            ContentType="audio/midi",
            Metadata={k: v[:2000] for k, v in metadata.items()},
            IfNoneMatch="*",
        )
        return "uploaded"
    except Exception as exc:
        response = getattr(exc, "response", {}) or {}
        code = str(response.get("Error", {}).get("Code", ""))
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in {"PreconditionFailed", "412"} or status == 412:
            return "already_exists"
        raise


def upload_candidate_no_overwrite(
    s3,
    bucket: str,
    candidate: MidiCandidate,
    data: bytes,
    metadata: dict[str, str],
) -> tuple[str, str]:
    """Put a new key conditionally, falling back to hash names if HEAD is denied."""
    digest = sha256_bytes(data)
    song = slugify(candidate.song_name)
    author = slugify(candidate.author)
    keys = [f"{song}.{author}/{song}.midi"]
    keys.extend(f"{song}.{author}/{song}_{digest[:width]}.midi" for width in (12, 20, 64))

    for key in keys:
        known_digest: str | None | object = None
        head_allowed = True
        try:
            response = s3.head_object(Bucket=bucket, Key=key)
            known_digest = response.get("Metadata", {}).get("sha256", "occupied")
        except Exception as exc:
            response = getattr(exc, "response", {}) or {}
            error = response.get("Error", {})
            code = str(error.get("Code", ""))
            status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in {"404", "NoSuchKey", "NotFound"} or status == 404:
                known_digest = None
            elif code in {"403", "AccessDenied"} or status == 403:
                head_allowed = False
            else:
                raise

        if known_digest == digest:
            return "already_exists", key
        if head_allowed and known_digest is not None:
            continue
        status = upload_no_overwrite(s3, bucket, key, data, metadata)
        if status == "uploaded":
            return status, key
        # A 412 means another object already owns this key. Try the content-hash
        # name if HEAD is restricted; conditional writes preserve no-overwrite.
        if not head_allowed and key == keys[-1]:
            return "already_exists", key

    raise RuntimeError("S3 base and hash-suffixed keys are already occupied.")


def store_local_midi(
    candidate: MidiCandidate,
    data: bytes,
    digest: str,
    data_root: Path = DATA_ROOT,
    previous_path: str = "",
) -> str:
    """Persist one MIDI under a clean slug; move a matching prior copy if present."""
    root = data_root.resolve()
    project_root = PROJECT_ROOT.resolve()
    if not root.is_relative_to(project_root):
        raise ValueError("Crawler output must remain inside this project.")
    directory = root / f"{slugify(candidate.song_name)}.{slugify(candidate.author)}"
    directory.mkdir(parents=True, exist_ok=True)
    song = slugify(candidate.song_name)
    target: Path | None = None
    for suffix in ("", "_" + digest[:12], "_" + digest[:20], "_" + digest):
        proposed = directory / f"{song}{suffix}.midi"
        if not proposed.exists():
            target = proposed
            break
        if sha256_bytes(proposed.read_bytes()) == digest:
            target = proposed
            break
    if target is None:
        raise RuntimeError("Local hash-suffixed names are occupied.")

    previous: Path | None = None
    if previous_path:
        candidate_path = (project_root / previous_path).resolve()
        if candidate_path.is_relative_to(root) and candidate_path.is_file():
            if sha256_bytes(candidate_path.read_bytes()) == digest:
                previous = candidate_path
    if previous and previous != target:
        if target.exists():
            previous.unlink()
        else:
            previous.replace(target)
    elif not target.exists():
        target.write_bytes(data)
    return str(target.relative_to(project_root))


def _record_for(candidate: MidiCandidate, filename: str, data: bytes) -> dict[str, Any]:
    valid, tracks, note_count, gm_class = validate_midi(data)
    return {
        "songName": candidate.song_name,
        "author": candidate.author,
        "link": candidate.midi_url,
        "source_url": candidate.source_url,
        "license": candidate.license_name,
        "license_url": candidate.license_url,
        "arranger": candidate.arranger,
        "work_number": candidate.work_number,
        "source_credit": candidate.source_credit,
        "instrument": candidate.instrument,
        "detected_midi_instrument_class": gm_class,
        "filename_in_archive": filename,
        "sha256": sha256_bytes(data),
        "tracks": tracks,
        "note_count": note_count,
        "valid_midi": valid,
        "status": "discovered",
        "local_path": "",
        "s3_key": "",
        "updated_at": datetime.now(UTC).isoformat(),
    }


def run_crawl(
    songs: list[str] | None = None,
    limit: int = 100,
    delay: float = REQUEST_INTERVAL_SECONDS,
    upload: bool = True,
    checkpoint_path: Path = CHECKPOINT_PATH,
    data_root: Path = DATA_ROOT,
) -> dict[str, int]:
    songs = songs or PRIORITY_SONGS
    state = checkpoint_load(checkpoint_path)
    records: list[dict[str, Any]] = state["records"]
    old_records = {
        (r.get("link"), r.get("filename_in_archive", "")): r for r in records if r.get("link")
    }
    crawled = MutopiaCrawler(delay=delay)
    candidates, search_reasons = crawled.discover(songs)
    counts = {
        "discovered": len(candidates),
        "downloaded": 0,
        "uploaded": 0,
        "skipped": 0,
        "failed": 0,
    }
    print(f"Mutopia: {len(candidates)} MIDI candidate(s) from {len(songs)} requested title(s).")
    for song, reason in search_reasons.items():
        print(f"  SKIP {song}: {reason}")

    s3 = None
    if upload:
        env = load_env_file(PROJECT_ROOT / ".env")
        try:
            s3, region = make_s3_client(env)
            print(
                f"S3 upload enabled: bucket=piano-midi region={region}; credentials not displayed."
            )
        except Exception as exc:
            code, status = safe_aws_error(exc)
            print(
                f"S3 upload disabled: code={code} http={status or 'n/a'}; "
                "credentials and request details hidden."
            )

    known_hashes = {
        record.get("sha256")
        for record in records
        if record.get("sha256") and record.get("status") in {"downloaded", "uploaded", "duplicate"}
    }
    processed = 0
    for candidate in candidates:
        if processed >= limit:
            break
        try:
            downloads = crawled.download(candidate.midi_url)
            for filename, data in downloads:
                existing = old_records.get((candidate.midi_url, filename))
                if existing and existing.get("status") in {
                    "uploaded",
                    "already_exists",
                    "duplicate",
                    "invalid_midi",
                }:
                    counts["skipped"] += 1
                    continue
                processed += 1
                if processed > limit:
                    break
                record = _record_for(candidate, filename, data)
                previous_path = existing.get("local_path", "") if existing else ""
                if not record["valid_midi"]:
                    record["status"] = "invalid_midi"
                    counts["failed"] += 1
                elif record["sha256"] in known_hashes and not (
                    existing and existing.get("status") in {"downloaded", "upload_pending"}
                ):
                    record["status"] = "duplicate"
                    counts["skipped"] += 1
                else:
                    known_hashes.add(record["sha256"])
                    record["local_path"] = store_local_midi(
                        candidate,
                        data,
                        record["sha256"],
                        data_root,
                        previous_path,
                    )
                    record["status"] = "downloaded"
                    counts["downloaded"] += 1

                    if s3 is not None:
                        try:
                            status, key = upload_candidate_no_overwrite(
                                s3,
                                "piano-midi",
                                candidate,
                                data,
                                {
                                    "sha256": record["sha256"],
                                    "source-url": candidate.source_url,
                                    "midi-url": candidate.midi_url,
                                    "license": candidate.license_name,
                                    "author": candidate.author,
                                    "source-credit": candidate.source_credit,
                                },
                            )
                        except Exception as exc:
                            # Persist the download/checkpoint and continue; network retry
                            # is handled by botocore, and a later run resumes the upload.
                            record["status"] = "upload_pending"
                            record["upload_error"] = type(exc).__name__
                            error_code, http_status = safe_aws_error(exc)
                            record["upload_error_code"] = error_code
                            record["upload_http_status"] = http_status
                        else:
                            record["status"] = status
                            record["s3_key"] = key
                            if status == "uploaded":
                                counts["uploaded"] += 1
                            else:
                                counts["skipped"] += 1
                record["updated_at"] = datetime.now(UTC).isoformat()
                if existing and existing in records:
                    records[records.index(existing)] = record
                else:
                    records.append(record)
                old_records[(candidate.midi_url, filename)] = record
                checkpoint_save(state, checkpoint_path)
                print(
                    f"  file {processed}: {record['status']}: "
                    f"{record['songName']} / {record['author']} ({record['sha256'][:12]})"
                )
        except Exception as exc:
            counts["failed"] += 1
            records.append(
                {
                    "songName": candidate.song_name,
                    "author": candidate.author,
                    "link": candidate.midi_url,
                    "source_url": candidate.source_url,
                    "license": candidate.license_name,
                    "status": "retry_pending",
                    "error_type": type(exc).__name__,
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            )
            checkpoint_save(state, checkpoint_path)
            print(f"  RETRY {candidate.song_name}: {type(exc).__name__}; checkpoint saved.")
    checkpoint_save(state, checkpoint_path)
    print(
        "Batch complete: "
        + ", ".join(f"{key}={value}" for key, value in counts.items())
        + f"; checkpoint={checkpoint_path.name}"
    )
    return counts


def upload_checkpoint(
    checkpoint_path: Path = CHECKPOINT_PATH,
    data_root: Path = DATA_ROOT,
) -> dict[str, int]:
    """Upload locally checkpointed files without revisiting the source site."""
    state = checkpoint_load(checkpoint_path)
    s3, region = make_s3_client(load_env_file(PROJECT_ROOT / ".env"))
    root = data_root.resolve()
    counts = {"uploaded": 0, "already_exists": 0, "skipped": 0, "failed": 0}
    pending = [
        record
        for record in state["records"]
        if record.get("status") in {"downloaded", "upload_pending"}
    ]
    print(
        f"S3 resume: {len(pending)} file(s), bucket=piano-midi region={region}; "
        "credentials not displayed."
    )
    for index, record in enumerate(pending, start=1):
        try:
            relative_path = Path(record.get("local_path", ""))
            local_path = (PROJECT_ROOT / relative_path).resolve()
            if not local_path.is_relative_to(root) or not local_path.is_file():
                raise ValueError("Checkpoint path is missing or outside data/crawler.")
            data = local_path.read_bytes()
            digest = sha256_bytes(data)
            if digest != record.get("sha256"):
                raise ValueError("Local file hash differs from the checkpoint.")
            valid, _, _, _ = validate_midi(data)
            if not valid:
                raise ValueError("Checkpoint file is not a valid MIDI sequence.")
            candidate = MidiCandidate(
                song_name=record["songName"],
                author=record["author"],
                piece_url=record["source_url"],
                midi_url=record["link"],
                instrument=record.get("instrument", "unknown"),
                license_name=record["license"],
                license_url=record.get("license_url", MUTOPIA_LICENSE),
                arranger=record.get("arranger", ""),
                work_number=record.get("work_number", ""),
                source_credit=record.get("source_credit", ""),
            )

            status, key = upload_candidate_no_overwrite(
                s3,
                "piano-midi",
                candidate,
                data,
                {
                    "sha256": digest,
                    "source-url": candidate.source_url,
                    "midi-url": candidate.midi_url,
                    "license": candidate.license_name,
                    "author": candidate.author,
                    "source-credit": candidate.source_credit,
                },
            )
            record["status"] = status
            record["s3_key"] = key
            counts[status] += 1
        except Exception as exc:
            counts["failed"] += 1
            record["status"] = "upload_pending"
            record["upload_error"] = type(exc).__name__
            error_code, http_status = safe_aws_error(exc)
            record["upload_error_code"] = error_code
            record["upload_http_status"] = http_status
        record["updated_at"] = datetime.now(UTC).isoformat()
        checkpoint_save(state, checkpoint_path)
        print(
            f"  [{index}/{len(pending)}] {record['status']}: "
            f"{record.get('songName', 'unknown')} / {record.get('author', 'unknown')}"
            + (
                f" (AWS {record['upload_error_code']} / HTTP {record['upload_http_status']})"
                if record.get("upload_error_code")
                else ""
            )
        )
    print("S3 resume complete: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    return counts


def run_self_test() -> None:
    assert slugify("Canon in D") == "canon_in_d"
    assert is_redistributable_license("Public Domain")
    assert is_redistributable_license("Creative Commons Attribution-ShareAlike 3.0")
    assert is_redistributable_license("Creative Commons Attribution 4.0")
    assert not is_redistributable_license("Creative Commons Attribution-NonCommercial 4.0")
    assert _catalog_match(
        "prelude in c major", "das wohltemperierte claviers i praeludium i", "bwv 846 piano"
    )
    assert not _catalog_match(
        "prelude in c major", "das wohltemperierte claviers i fuga i", "bwv 846 piano"
    )
    candidate = MidiCandidate(
        "Canon in D",
        "J. Pachelbel",
        "https://example.test/piece",
        "https://example.test/file.mid",
        "Violin",
        "Creative Commons Attribution 3.0",
        "https://creativecommons.org/licenses/by/3.0/",
    )
    taken = {"canon_in_d.j_pachelbel/canon_in_d.midi": "different-content"}
    key = choose_s3_key(candidate, "a" * 64, lambda value: taken.get(value))
    assert key == "canon_in_d.j_pachelbel/canon_in_d_aaaaaaaaaaaa.midi"

    class FakeS3Error(Exception):
        def __init__(self, code: str, status: int) -> None:
            super().__init__(code)
            self.response = {
                "Error": {"Code": code},
                "ResponseMetadata": {"HTTPStatusCode": status},
            }

    class FakeS3:
        def __init__(self, head_denied: bool = False) -> None:
            self.objects: dict[str, tuple[bytes, dict[str, str]]] = {}
            self.head_denied = head_denied

        def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:
            del Bucket
            if self.head_denied:
                raise FakeS3Error("AccessDenied", 403)
            if Key not in self.objects:
                raise FakeS3Error("404", 404)
            return {"Metadata": self.objects[Key][1]}

        def put_object(self, **kwargs) -> dict[str, str]:
            key = kwargs["Key"]
            assert kwargs["IfNoneMatch"] == "*"
            if key in self.objects:
                raise FakeS3Error("PreconditionFailed", 412)
            metadata = dict(kwargs["Metadata"])
            self.objects[key] = (kwargs["Body"], metadata)
            return {"ETag": "self-test"}

    payload = b"MThd" + b"self-test midi payload"
    fake = FakeS3()
    status, base_key = upload_candidate_no_overwrite(
        fake, "piano-midi", candidate, payload, {"sha256": sha256_bytes(payload)}
    )
    assert status == "uploaded"
    status, same_key = upload_candidate_no_overwrite(
        fake, "piano-midi", candidate, payload, {"sha256": sha256_bytes(payload)}
    )
    assert status == "already_exists" and same_key == base_key
    alternate = payload + b" different"
    status, alternate_key = upload_candidate_no_overwrite(
        fake, "piano-midi", candidate, alternate, {"sha256": sha256_bytes(alternate)}
    )
    assert status == "uploaded" and alternate_key != base_key
    denied_head = FakeS3(head_denied=True)
    denied_head.objects[base_key] = (payload, {"sha256": sha256_bytes(payload)})
    status, safe_key = upload_candidate_no_overwrite(
        denied_head,
        "piano-midi",
        candidate,
        alternate,
        {"sha256": sha256_bytes(alternate)},
    )
    assert status == "uploaded" and safe_key != base_key
    assert denied_head.objects[base_key][0] == payload

    with mido.MidiFile() as midi:
        track = mido.MidiTrack()
        midi.tracks.append(track)
        track.append(mido.Message("note_on", note=60, velocity=64, time=0))
        track.append(mido.Message("note_off", note=60, velocity=0, time=480))
        buffer = io.BytesIO()
        midi.save(file=buffer)
    midi_data = buffer.getvalue()
    valid, tracks, notes, instrument = validate_midi(midi_data)
    assert valid and tracks == 1 and notes == 1 and instrument == "unspecified"

    with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as temp_dir:
        temp_root = Path(temp_dir)
        checkpoint_path = temp_root / "his.json"
        state = {
            "version": 1,
            "records": [
                {
                    "songName": "Canon in D",
                    "author": "J. Pachelbel",
                    "link": "https://example.test/file.mid",
                }
            ],
        }
        checkpoint_save(state, checkpoint_path)
        assert checkpoint_load(checkpoint_path) == state
        legacy = temp_root / "legacy.json"
        legacy.write_text(
            json.dumps(
                [
                    {
                        "songName": "Canon in D",
                        "author": "J. Pachelbel",
                        "link": "https://example.test/file.mid",
                    }
                ]
            )
        )
        assert checkpoint_load(legacy)["records"][0]["songName"] == "Canon in D"

        root = temp_root / "data" / "crawler"
        stale = root / "canon_in_d.j_pachelbel_16531706" / "canon_in_d.midi"
        stale.parent.mkdir(parents=True)
        stale.write_bytes(midi_data)
        local = store_local_midi(
            candidate,
            midi_data,
            sha256_bytes(midi_data),
            root,
            str(stale.relative_to(PROJECT_ROOT)),
        )
        assert local.endswith("data/crawler/canon_in_d.j_pachelbel/canon_in_d.midi")
        assert not stale.exists()
        assert sha256_bytes((PROJECT_ROOT / local).read_bytes()) == sha256_bytes(midi_data)

    print(
        "Crawler self-test passed: license filter, MIDI validation, checkpoint/resume, "
        "naming, and conditional S3 no-overwrite."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect licensed MIDI files from Mutopia and upload to S3."
    )
    parser.add_argument("--song", action="append", dest="songs", choices=PRIORITY_SONGS)
    parser.add_argument("--limit", type=int, default=100, help="maximum MIDI files per run")
    parser.add_argument(
        "--delay",
        type=float,
        default=REQUEST_INTERVAL_SECONDS,
        help="minimum seconds between requests to one host",
    )
    parser.add_argument(
        "--download-only", action="store_true", help="download locally and leave S3 upload pending"
    )
    parser.add_argument("--self-test", action="store_true", help="run lightweight integrity checks")
    parser.add_argument(
        "--upload-pending",
        action="store_true",
        help="upload local downloaded/upload_pending checkpoint files without crawling again",
    )
    parser.add_argument(
        "--check-aws",
        action="store_true",
        help="verify credentials and bucket access without downloading or uploading",
    )
    args = parser.parse_args(argv)
    if args.self_test:
        run_self_test()
        return 0
    if args.upload_pending:
        try:
            upload_checkpoint()
        except Exception as exc:
            code, status = safe_aws_error(exc)
            print(
                f"Checkpoint upload could not start: code={code} http={status or 'n/a'}; "
                "details and credentials hidden.",
                file=sys.stderr,
            )
            return 1
        return 0
    if args.check_aws:
        try:
            _, region = make_s3_client(load_env_file(PROJECT_ROOT / ".env"))
        except Exception as exc:
            code, status = safe_aws_error(exc)
            print(
                f"AWS check failed: code={code} http={status or 'n/a'}; "
                "credentials and request details hidden.",
                file=sys.stderr,
            )
            return 1
        print(
            "AWS credentials verified via STS in "
            f"{region}. S3 write permission is checked during conditional upload."
        )
        return 0
    try:
        run_crawl(args.songs, args.limit, args.delay, upload=not args.download_only)
    except Exception as exc:
        print(f"Crawler stopped safely: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
