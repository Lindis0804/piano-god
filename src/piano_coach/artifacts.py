"""Persist an uploaded GarageBand project with its MIDI and event matrix."""

import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from django.conf import settings

from .archive import BandArchive, Limits
from .errors import AnalysisError
from .midi_matrix import write_midi_matrix
from .result_log import write_analysis_log


def persist_analysis(
    stream: BinaryIO,
    filename: str,
    result: dict,
    *,
    limits: Limits,
) -> dict:
    """Save validated package contents and best-effort MIDI/CSV artifacts atomically."""
    archive = BandArchive(stream, filename, limits)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(archive.name).stem).strip("_-")[:80]
    slug = slug or "garageband_project"
    folder_name = f"{slug}_{uuid.uuid4().hex}"
    data_dir = Path(settings.DATA_DIR).resolve()
    staging = None
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{folder_name}_", dir=data_dir))
        band_dir = staging / f"{slug}.band"
        band_dir.mkdir()
        for name in sorted(archive.entries):
            destination = band_dir.joinpath(*PurePosixPath(name).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(name))

        warnings = result.setdefault("warnings", [])
        project_data = result["project_data"]
        alternative = result["project"].get("selected_alternative")
        project_path = f"Alternatives/{alternative}/ProjectData" if alternative else "ProjectData"
        project_path = archive.find(project_path)
        stats = None
        parser_error = None
        if project_path is None:
            parser_error = "selected_project_data_missing"
        else:
            raw_project_data = archive.read(project_path, metadata=True)
            midi_path = staging / f"{slug}.mid"
            matrix_path = staging / f"{slug}_matrix.csv"
            try:
                track_count = result.get("metrics", {}).get("track_count", {}).get("value")
                stats = write_midi_matrix(raw_project_data, track_count, midi_path, matrix_path)
            except Exception as exc:  # Parser support varies across GarageBand/Logic versions.
                parser_error = type(exc).__name__
                midi_path.unlink(missing_ok=True)
                matrix_path.unlink(missing_ok=True)

        final_dir = data_dir / folder_name
        os.replace(staging, final_dir)
        staging = None

        def relative(path: Path) -> str:
            return path.relative_to(data_dir).as_posix()

        artifacts = {
            "status": "extracted" if stats is not None else "source_saved_midi_unavailable",
            "directory": relative(final_dir),
            "band": relative(final_dir / f"{slug}.band"),
            "midi": relative(final_dir / f"{slug}.mid") if stats is not None else None,
            "matrix_csv": relative(final_dir / f"{slug}_matrix.csv") if stats is not None else None,
            "matrix_fields": 17 if stats is not None else None,
            "stats": stats,
        }
        result["artifacts"] = artifacts
        if stats is not None:
            project_data["midi_notes_status"] = "extracted"
            project_data["region_timing_status"] = "extracted"
            result["practice"]["note_count"] = stats["note_count"]
            result["practice"]["status"] = "partial_session_information_unavailable"
            result["warnings"] = [
                warning
                for warning in warnings
                if not warning.startswith(
                    "ProjectData nhị phân chưa giải mã track/region/take/MIDI:"
                )
            ]
            if stats["loop_region_count"]:
                result["warnings"].append(
                    "Một số MIDI region có loop; CSV ghi sự kiện vùng gốc, không nhân bản loop."
                )
        else:
            result["warnings"].append(
                f"Đã lưu file .band nhưng không xuất được MIDI/ma trận ({parser_error})."
            )
        write_analysis_log(result)
        return result
    except AnalysisError:
        raise
    except OSError as exc:
        raise AnalysisError(
            "artifact_write_failed",
            "Không lưu được bộ dữ liệu phân tích vào data/.",
            500,
        ) from exc
    finally:
        archive.close()
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
