import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from .analyzer import analyze_band
from .archive import Limits
from .errors import AnalysisError, LimitExceeded


def analyze_path(path: Path, **options):
    if not path.is_dir():
        with path.open("rb") as stream:
            return analyze_band(stream, path.name, **options)
    if path.suffix.lower() != ".band" or path.is_symlink():
        raise AnalysisError(
            "not_band_project", "Đường dẫn phải là package .band, không phải symlink."
        )
    limits = Limits()
    size = 0
    count = 0
    with tempfile.TemporaryFile() as stream:
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for item in sorted(path.rglob("*")):
                if item.is_symlink():
                    raise AnalysisError("unsafe_package", "Package chứa symlink.")
                if not item.is_file():
                    continue
                count += 1
                member_size = item.stat().st_size
                size += member_size
                if (
                    size > limits.expanded_bytes
                    or member_size > limits.member_bytes
                    or count > limits.files
                ):
                    raise LimitExceeded("Package vượt giới hạn xử lý.")
                archive.write(item, str(Path(path.name) / item.relative_to(path)))
                if stream.tell() > limits.upload_bytes:
                    raise LimitExceeded("Package nén vượt giới hạn upload.")
        stream.seek(0)
        return analyze_band(stream, path.name + ".zip", **options)


def main():
    parser = argparse.ArgumentParser(description="Đọc thông số GarageBand .band hoặc .band.zip")
    parser.add_argument("path", type=Path)
    parser.add_argument("--alternative", default=None)
    parser.add_argument("--include-candidates", action="store_true")
    args = parser.parse_args()
    try:
        result = analyze_path(
            args.path, alternative=args.alternative, include_candidates=args.include_candidates
        )
    except (AnalysisError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
