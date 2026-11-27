"""Store raw uploads and rendered assets outside SQLite, under generated names."""
import logging
import os
import re
import sqlite3
import unicodedata
import uuid
from pathlib import Path

from prakriya.database import Database
from prakriya.projects.errors import ProjectError

_MEDIA_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_BLOB_NAME = re.compile(r"[a-f0-9]{32}\.blob\Z")
_LOG = logging.getLogger(__name__)


def upload_type(filename: str, claimed_type: str | None) -> tuple[str, str]:
    name = unicodedata.normalize("NFKC", filename or "")
    if (not name or len(name.encode("utf-8")) > 255 or name.startswith(".") or name != name.strip()
            or any(char in name for char in '/\\:<>|?*"') or any(unicodedata.category(c).startswith("C") for c in name)):
        raise ProjectError(422, "unsafe_filename", "Use a plain filename without paths or control characters.")
    media_type = _MEDIA_TYPES.get(Path(name).suffix.lower())
    if not media_type or claimed_type not in (None, "application/octet-stream", media_type):
        raise ProjectError(415, "unsupported_file_type", "Use a PDF, PNG or JPEG with its matching media type.")
    return name, media_type


def validate_signature(data: bytes, media_type: str) -> None:
    signatures = {"application/pdf": b"%PDF-", "image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
    if not data.startswith(signatures[media_type]):
        raise ProjectError(415, "file_signature_mismatch", "The file does not match its declared format.")


class FileStorage:
    def __init__(self, root: Path, database: Database):
        self.database = database
        with database.connect() as db:
            namespace = db.execute("SELECT id FROM file_storage").fetchone()[0]
        self.root = root / namespace

    def _path(self, blob: str) -> Path:
        if not _BLOB_NAME.fullmatch(blob):
            raise ValueError("Invalid stored blob identifier.")
        return self.root / blob

    def put(self, data: bytes) -> str:
        """Call under the database write lock, before publishing the blob reference."""
        self.root.mkdir(parents=True, exist_ok=True)
        blob = f"{uuid.uuid4().hex}.blob"
        with self._path(blob).open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if hasattr(os, "O_DIRECTORY"):
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return blob

    def get(self, blob: str) -> bytes:
        try:
            return self._path(blob).read_bytes()
        except FileNotFoundError as exc:
            raise ProjectError(409, "file_missing", "The stored file is missing. Re-upload or reprocess it.") from exc

    def collect(self) -> None:
        """Remove unreferenced files after commits, or after an interrupted transaction."""
        if not self.root.is_dir():
            return
        try:
            with self.database.write() as db:
                used = {row[0] for row in db.execute("SELECT blob FROM manual_files UNION ALL SELECT blob FROM manual_assets")}
                for path in self.root.iterdir():
                    if _BLOB_NAME.fullmatch(path.name) and path.name not in used:
                        path.unlink(missing_ok=True)
        except (OSError, sqlite3.OperationalError):
            _LOG.warning("Manual file cleanup will be retried", exc_info=True)
