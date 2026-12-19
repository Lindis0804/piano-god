"""Keep the latest completed analysis as one readable JSON document."""

import json
import os
import tempfile
from pathlib import Path

from .errors import AnalysisError

LOG_PATH = Path(
    os.environ.get("PIANO_COACH_LOG_PATH", Path(__file__).resolve().parents[2] / "log.json")
)


def write_analysis_log(result: dict) -> None:
    temporary_path = None
    try:
        content = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=LOG_PATH.parent,
            prefix=".log-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(content)
        os.replace(temporary_path, LOG_PATH)
    except OSError as exc:
        raise AnalysisError(
            "log_write_failed", "Phân tích hoàn tất nhưng không ghi được log.json.", 500
        ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
