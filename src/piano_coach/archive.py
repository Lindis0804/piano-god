"""Bounded ZIP reader. Never extracts uploads or follows paths from project metadata."""

import stat
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import BinaryIO

from .errors import AnalysisError, LimitExceeded


@dataclass(frozen=True)
class Limits:
    upload_bytes: int = 128 * 1024 * 1024
    expanded_bytes: int = 512 * 1024 * 1024
    member_bytes: int = 128 * 1024 * 1024
    metadata_bytes: int = 16 * 1024 * 1024
    files: int = 2048


class BandArchive:
    def __init__(self, stream: BinaryIO, filename: str, limits: Limits):
        self.limits = limits
        stream.seek(0, 2)
        self.size = stream.tell()
        stream.seek(0)
        if self.size > limits.upload_bytes:
            raise LimitExceeded("File upload vượt giới hạn dung lượng.")
        if not filename.lower().endswith((".band", ".zip")):
            raise AnalysisError("unsupported_file", "Cần file .band.zip hoặc .band dạng ZIP.", 415)
        try:
            self.zip = zipfile.ZipFile(stream)
        except (zipfile.BadZipFile, OSError) as exc:
            raise AnalysisError(
                "invalid_archive", "File không phải ZIP hợp lệ. Hãy nén toàn bộ package .band."
            ) from exc
        try:
            self._index(filename)
        except Exception:
            self.zip.close()
            raise

    def _index(self, filename: str):
        entries = self.zip.infolist()
        if len(entries) > self.limits.files:
            raise LimitExceeded("Archive chứa quá nhiều mục.")
        total = 0
        seen = set()
        files = {}
        for entry in entries:
            name = entry.filename
            parts = name.rstrip("/").split("/")
            if (
                name.startswith("/")
                or "\\" in name
                or ":" in name
                or any(p in ("", ".", "..") for p in parts)
                or any(ord(c) < 32 for c in name)
            ):
                raise AnalysisError("unsafe_archive", "Archive chứa đường dẫn không hợp lệ.")
            key = unicodedata.normalize("NFC", name.rstrip("/")).casefold()
            if key in seen:
                raise AnalysisError("unsafe_archive", "Archive chứa đường dẫn trùng nhau.")
            seen.add(key)
            mode = entry.external_attr >> 16
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise AnalysisError("unsafe_archive", "Không hỗ trợ symlink hoặc file đặc biệt.")
            if entry.flag_bits & 1:
                raise AnalysisError("encrypted_archive", "Không hỗ trợ ZIP có mật khẩu.")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise AnalysisError("unsupported_compression", "Chỉ hỗ trợ ZIP Store/Deflate.")
            total += entry.file_size
            if entry.file_size > self.limits.member_bytes or total > self.limits.expanded_bytes:
                raise LimitExceeded("Dữ liệu sau giải nén vượt giới hạn.")
            if entry.is_dir() or "__MACOSX" in parts or parts[-1] == ".DS_Store":
                continue
            files[name] = entry

        roots = set()
        for name in files:
            parts = PurePosixPath(name).parts
            for index, part in enumerate(parts[:-1]):
                if part.lower().endswith(".band"):
                    roots.add("/".join(parts[: index + 1]))
                    break
        if len(roots) > 1:
            raise AnalysisError("multiple_projects", "Chỉ upload một project .band mỗi lần.")
        root = next(iter(roots), "")
        prefix = root + "/" if root else ""
        if root and any(not name.startswith(prefix) for name in files):
            raise AnalysisError("extra_files", "ZIP chỉ được chứa một package .band.")
        self.entries = {name[len(prefix) :]: entry for name, entry in files.items()}
        self.name = PurePosixPath(root).name if root else PurePosixPath(filename).name
        if self.name.lower().endswith(".zip"):
            self.name = self.name[:-4]
        if not self.name.lower().endswith(".band"):
            self.name += ".band"
        self.expanded_size = total
        self.lookup = {name.casefold(): name for name in self.entries}
        has_project = any(
            name.casefold() == "projectdata"
            or (
                len(PurePosixPath(name).parts) == 3
                and name.casefold().startswith("alternatives/")
                and PurePosixPath(name).name.casefold() == "projectdata"
            )
            for name in self.entries
        )
        if not has_project:
            raise AnalysisError("not_band_project", "Không tìm thấy ProjectData trong package.")

    def find(self, name: str) -> str | None:
        return self.lookup.get(name.casefold())

    def read(self, name: str, *, metadata: bool = False) -> bytes:
        limit = self.limits.metadata_bytes if metadata else self.limits.member_bytes
        if self.entries[name].file_size > limit:
            raise LimitExceeded(f"File {name} vượt giới hạn đọc.")
        try:
            with self.zip.open(self.entries[name]) as stream:
                data = stream.read(limit + 1)
        except (zipfile.BadZipFile, RuntimeError, EOFError, OSError, zlib.error) as exc:
            raise AnalysisError("corrupt_archive", f"Không đọc được {name}.") from exc
        if len(data) > limit:
            raise LimitExceeded(f"File {name} vượt giới hạn đọc.")
        return data

    def close(self):
        self.zip.close()
