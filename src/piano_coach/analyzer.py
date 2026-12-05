"""Extract verified metadata; private ProjectData remains explicitly best-effort."""

import hashlib
import io
import math
import plistlib
import re
import struct
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import BinaryIO
from xml.parsers.expat import ExpatError

import soundfile

from .archive import BandArchive, Limits
from .errors import AnalysisError
from .result_log import write_analysis_log

LEGACY = "com_apple_garageband_metadata_"
FIELDS = {
    "tempo_bpm": ("BeatsPerMinute", LEGACY + "songTempo"),
    "time_signature_numerator": ("SongSignatureNumerator", LEGACY + "songSignatureNominator"),
    "time_signature_denominator": ("SongSignatureDenominator", LEGACY + "songSignatureDeNominator"),
    "key": ("SongKey", LEGACY + "songKey"),
    "scale": ("SongGenderKey", LEGACY + "songGender"),
    "track_count": ("NumberOfTracks", LEGACY + "numberOfArrangeTracks"),
    "sample_rate_hz": ("SampleRate",),
    "title": (LEGACY + "songTitle",),
    "artist": (LEGACY + "artistName",),
    "composer": (LEGACY + "composer",),
}
DESCRIPTIONS = {
    "tempo_bpm": "Tempo được thiết lập; không phải tốc độ chơi đo từ audio.",
    "time_signature_numerator": "Số phách theo số chỉ nhịp của dự án.",
    "time_signature_denominator": "Mẫu số của số chỉ nhịp.",
    "key": "Giọng được khai báo trong dự án.",
    "scale": "Thang âm được khai báo trong dự án.",
    "track_count": "Số track được metadata báo cáo; không phải số lần tập.",
    "sample_rate_hz": "Tần số lấy mẫu của dự án.",
    "title": "Tên tác phẩm trong metadata.",
    "artist": "Nghệ sĩ trong metadata.",
    "composer": "Tác giả trong metadata.",
}
AUDIO_EXTENSIONS = {".wav", ".wave", ".aif", ".aiff", ".aifc", ".caf", ".mp3", ".m4a", ".aac"}


def json_safe(value, depth=0, budget=None):
    """Bound output size and omit binary blobs; never instantiate archived classes."""
    budget = [5000] if budget is None else budget
    budget[0] -= 1
    if budget[0] < 0 or depth > 20:
        return "<truncated>"
    if isinstance(value, bytes):
        return {"type": "binary", "size_bytes": len(value)}
    if isinstance(value, plistlib.UID):
        return {"uid": value.data}
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        result = {}
        for k, v in list(value.items())[:500]:
            if budget[0] <= 0:
                result["_truncated"] = True
                break
            result[str(k)[:256]] = json_safe(v, depth + 1, budget)
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value[:500]:
            if budget[0] <= 0:
                result.append("<truncated>")
                break
            result.append(json_safe(item, depth + 1, budget))
        return result
    return value[:1024] if isinstance(value, str) else value


def read_plist(data: bytes):
    try:
        return plistlib.loads(data)
    except (
        plistlib.InvalidFileException,
        ExpatError,
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
        IndexError,
        struct.error,
    ) as exc:
        # plistlib XML and binary errors have different classes. Inputs stay data only.
        raise AnalysisError("invalid_plist", "Không đọc được property list.") from exc


def inspect_project_data(data: bytes, source: str, include_candidates: bool):
    report = {
        "source": source,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "format": "opaque_binary",
        "region_names": [],
        "name_candidates": [],
        "region_timing_status": "unsupported",
        "midi_notes_status": "unsupported",
    }
    blobs = [(source, data)]
    if data.startswith(b"#G\xc0\xab"):
        report["format"] = "logic_binary"
    elif data.startswith(b"bplist00") or data.lstrip().startswith((b"<?xml", b"<plist")):
        parsed = read_plist(data)
        report["format"] = "binary_plist" if data.startswith(b"bplist00") else "xml_plist"
        report["structure"] = json_safe(parsed)
        blobs = []
        stack = [(parsed, "$", 0)]
        visited = set()
        nodes = 0
        while stack and nodes < 10000:
            obj, path, depth = stack.pop()
            nodes += 1
            if depth > 30:
                continue
            if isinstance(obj, (list, dict)):
                if id(obj) in visited:
                    continue
                visited.add(id(obj))
            if isinstance(obj, dict):
                for key, value in list(obj.items())[:500]:
                    child = f"{path}.{key}"
                    # Only explicit semantic keys; generic 'name' is NOT a region name.
                    if key in ("regionName", "RegionName") and isinstance(value, str):
                        report["region_names"].append(
                            {
                                "name": value[:512],
                                "source": source,
                                "path": child,
                                "evidence": "explicit_plist_key",
                            }
                        )
                    stack.append((value, child, depth + 1))
            elif isinstance(obj, list):
                stack.extend(
                    (value, f"{path}[{i}]", depth + 1) for i, value in enumerate(obj[:5000])
                )
            elif isinstance(obj, bytes):
                blobs.append((f"{source}:{path}", obj))
        report["region_names"] = report["region_names"][:500]
    if include_candidates:
        seen = set()
        for blob_source, blob in blobs:
            for match in re.finditer(rb"[\x20-\x7e\x80-\xff]{4,512}", blob):
                try:
                    name = match.group().decode("utf-8").strip()
                except UnicodeDecodeError:
                    continue
                if len(name) < 4 or not name.isprintable() or not any(c.isalpha() for c in name):
                    continue
                if name in seen:
                    continue
                seen.add(name)
                report["name_candidates"].append(
                    {
                        "text": name,
                        "source": blob_source,
                        "byte_offset": match.start(),
                        "confidence": "unverified_string_not_a_confirmed_region",
                    }
                )
                if len(report["name_candidates"]) >= 100:
                    break
            if len(report["name_candidates"]) >= 100:
                break
    return report


def analyze_band(
    stream: BinaryIO,
    filename: str,
    *,
    alternative: str | None = None,
    include_candidates: bool = False,
    limits: Limits | None = None,
) -> dict:
    archive = BandArchive(stream, filename, limits or Limits())
    try:
        result = _analyze(archive, alternative, include_candidates)
    finally:
        archive.close()
    write_analysis_log(result)
    return result


def _analyze(archive: BandArchive, alternative: str | None, include_candidates: bool):
    warnings = []
    alternatives = sorted(
        {
            PurePosixPath(name).parts[1]
            for name in archive.entries
            if len(PurePosixPath(name).parts) == 3
            and name.casefold().startswith("alternatives/")
            and PurePosixPath(name).name.casefold() == "projectdata"
        }
    )
    if alternative is not None and alternative not in alternatives:
        raise AnalysisError("unknown_alternative", "Alternative không tồn tại trong package.", 400)
    selected = alternative or (alternatives[0] if alternatives else None)
    if len(alternatives) > 1 and alternative is None:
        warnings.append("Có nhiều alternative; chọn mục đầu tiên, không suy đoán mục đang active.")
    base = f"Alternatives/{selected}/" if selected else ""
    project_path = archive.find(base + "ProjectData")
    metadata_path = archive.find(base + "MetaData.plist")
    # Root metadata can be stale when an alternative exists; do not silently merge it.
    metadata = {}
    if metadata_path:
        try:
            metadata = read_plist(archive.read(metadata_path, metadata=True))
            if not isinstance(metadata, dict):
                metadata = {}
                warnings.append("Metadata không phải dictionary.")
        except AnalysisError as exc:
            if exc.status == 413:
                raise
            warnings.append(f"Không đọc được {metadata_path}: {exc.code}.")
    else:
        warnings.append("Không có MetaData.plist cho alternative được chọn.")

    metrics = {}
    for field, aliases in FIELDS.items():
        value = None
        key = None
        for alias in aliases:
            candidate = metadata.get(alias)
            if isinstance(candidate, bool):
                continue
            if field in ("key", "scale", "title", "artist", "composer"):
                valid = isinstance(candidate, str) and bool(candidate.strip())
            else:
                valid = (
                    isinstance(candidate, (int, float))
                    and math.isfinite(candidate)
                    and candidate >= 0
                    and (field == "track_count" or candidate > 0)
                )
            if valid:
                value, key = candidate, alias
                break
        metrics[field] = {
            "value": value,
            "status": "extracted" if key else "unavailable",
            "source": f"{metadata_path}:{key}" if key else None,
            "meaning": DESCRIPTIONS[field],
        }

    info = {}
    info_path = archive.find("Resources/ProjectInformation.plist")
    if info_path:
        try:
            info = read_plist(archive.read(info_path, metadata=True))
        except AnalysisError as exc:
            if exc.status == 413:
                raise
            warnings.append("Không đọc được ProjectInformation.plist.")

    project = inspect_project_data(
        archive.read(project_path, metadata=True), project_path, include_candidates
    )
    if project["format"] == "opaque_binary" and not metadata:
        raise AnalysisError(
            "unsupported_project", "ProjectData không nhận diện được và thiếu metadata."
        )
    audio_files = []
    for name in sorted(archive.entries):
        if PurePosixPath(name).suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        record = {
            "path": name,
            "size_bytes": archive.entries[name].file_size,
            "duration_seconds": None,
            "sample_rate_hz": None,
            "channels": None,
            "subtype": None,
            "status": "unsupported_or_invalid_audio",
        }
        try:
            audio = soundfile.info(io.BytesIO(archive.read(name)))
            record.update(
                duration_seconds=round(audio.duration, 6),
                sample_rate_hz=audio.samplerate,
                channels=audio.channels,
                frames=audio.frames,
                format=audio.format,
                subtype=audio.subtype,
                status="extracted",
            )
        except (soundfile.LibsndfileError, ValueError, OverflowError):
            pass
        audio_files.append(record)

    warnings.extend(
        [
            "ProjectData nhị phân chưa giải mã track/region/take/MIDI: "
            "không suy ra số nốt hay điểm chơi.",
            "Thời lượng audio nguồn không phải thời gian luyện tập; "
            "có thể chứa loop, backing hoặc preview.",
            "Không suy ra ngày tập từ ngày upload hoặc timestamp trong ZIP.",
        ]
    )
    if include_candidates:
        warnings.append(
            "name_candidates chỉ là chuỗi UTF-8 tìm thấy; có thể là tên plugin hoặc rác."
        )
    return {
        "schema_version": "1.0",
        "status": "partial",
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "project": {
            "name": archive.name,
            "upload_bytes": archive.size,
            "expanded_bytes": archive.expanded_size,
            "file_count": len(archive.entries),
            "alternatives": alternatives,
            "selected_alternative": selected,
            "information": json_safe(info),
        },
        "metrics": metrics,
        "metadata": {"source": metadata_path, "values": json_safe(metadata)},
        "project_data": project,
        "audio_files": audio_files,
        "practice": {
            "date": None,
            "duration_seconds": None,
            "take_count": None,
            "note_count": None,
            "song_names": None,
            "status": "requires_supported_region_decoder_and_session_information",
        },
        "warnings": warnings,
    }
