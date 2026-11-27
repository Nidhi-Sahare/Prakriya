"""Project manual lifecycle, cached processing, and publication of generated drafts."""
import logging
import sqlite3
import uuid
from time import time

from prakriya.database import Database, json_text, timestamp
from prakriya.manual.extraction import generate
from prakriya.manual.ollama import Ollama
from prakriya.manual.pipeline import DocumentProcessor
from prakriya.projects.errors import ProjectError
from prakriya.projects.files import FileStorage, upload_type, validate_signature
from prakriya.manual.schemas import ManualAnalysis, ManualContent
from prakriya.projects.schemas import ContentView, ManualFile, ProcessRequest, ProcessResult
from prakriya.projects.store import (
    content_view, file_view, is_processing, manual_rows, plan_view, project_row, require_idle, stored_plan, write_plan,
)
from prakriya.schemas import ReviewStatus

_LOG = logging.getLogger(__name__)


def _file_row(db: sqlite3.Connection, project_id: str, file_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM manual_files WHERE project_id = ? AND id = ?", (project_id, file_id)).fetchone()
    if row is None:
        raise ProjectError(404, "manual_file_not_found", "The file does not belong to this project.")
    return row


def _manuals_changed(db: sqlite3.Connection, row: sqlite3.Row) -> None:
    plan = stored_plan(row)
    if plan and row["plan_status"] in ("reviewed", "approved"):
        write_plan(db, row["id"], plan.model_copy(update={"review_status": ReviewStatus.DRAFT}), "draft")
        db.execute("UPDATE projects SET analysis = NULL WHERE id = ?", (row["id"],))
    else:
        db.execute("UPDATE projects SET analysis = NULL, updated_at = ?, revision = revision + 1 WHERE id = ?",
                   (timestamp(), row["id"]))


class ProjectManuals:
    def __init__(self, database: Database, files: FileStorage, processor: DocumentProcessor, llm: Ollama,
                 project_file_limit: int, max_vision_pages: int, max_context_chars: int):
        self.database = database
        self.files = files
        self.processor = processor
        self.llm = llm
        self.project_file_limit = project_file_limit
        self.max_vision_pages = max_vision_pages
        self.max_context_chars = max_context_chars
        self.lease_s = max(300, processor.max_pages * processor.ocr.timeout_s + 120, llm.timeout_s * 2 + 120)

    def list_files(self, project_id: str) -> list[ManualFile]:
        with self.database.read() as db:
            project_row(db, project_id)
            return [file_view(f) for f in manual_rows(db, project_id)]

    def get(self, project_id: str, file_id: str) -> ManualFile:
        with self.database.read() as db:
            project_row(db, project_id)
            return file_view(_file_row(db, project_id, file_id))

    def download(self, project_id: str, file_id: str) -> tuple[ManualFile, bytes]:
        with self.database.write() as db:
            project_row(db, project_id)
            row = _file_row(db, project_id, file_id)
            return file_view(row), self.files.get(row["blob"])

    def asset(self, project_id: str, asset_id: str) -> bytes:
        with self.database.write() as db:
            project_row(db, project_id)
            row = db.execute("""SELECT a.blob FROM manual_assets a JOIN manual_files f ON f.id = a.file_id
                                WHERE f.project_id = ? AND a.id = ?""", (project_id, asset_id)).fetchone()
            if not row:
                raise ProjectError(404, "manual_asset_not_found", "The diagram does not belong to this project.")
            return self.files.get(row["blob"])

    def upload(self, project_id: str, uploads: list[tuple[str, str | None, bytes]]) -> list[ManualFile]:
        with self.database.read() as db:
            require_idle(project_row(db, project_id))
        validated = []
        for name, content_type, data in uploads:
            filename, media_type = upload_type(name, content_type)
            validate_signature(data, media_type)
            try:
                self.processor.validate(data, media_type)
            except ValueError as exc:
                raise ProjectError(422, "invalid_manual", str(exc), filename=filename) from exc
            validated.append((filename, media_type, data))
        try:
            with self.database.write() as db:
                row = project_row(db, project_id)
                require_idle(row)
                existing = manual_rows(db, project_id)
                if len(existing) + len(validated) > self.project_file_limit:
                    raise ProjectError(413, "project_file_limit", "The project has reached its manual file limit.")
                position = existing[-1]["position"] + 1 if existing else 1
                created = []
                for filename, media_type, data in validated:
                    file_id = uuid.uuid4().hex
                    db.execute("""INSERT INTO manual_files(id, project_id, filename, media_type, size, position,
                                  created_at, blob) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                               (file_id, project_id, filename, media_type, len(data), position, timestamp(),
                                self.files.put(data)))
                    created.append(file_view(_file_row(db, project_id, file_id)))
                    position += 1
                _manuals_changed(db, row)
                return created
        except Exception:
            self.files.collect()
            raise

    def delete(self, project_id: str, file_id: str) -> None:
        with self.database.write() as db:
            row = project_row(db, project_id)
            require_idle(row)
            _file_row(db, project_id, file_id)
            db.execute("DELETE FROM manual_files WHERE id = ?", (file_id,))
            _manuals_changed(db, row)
        self.files.collect()

    def content(self, project_id: str) -> ContentView:
        with self.database.read() as db:
            return content_view(db, project_row(db, project_id))

    def _assert_owner(self, db: sqlite3.Connection, project_id: str, token: str) -> sqlite3.Row:
        row = project_row(db, project_id)
        if row["processing_token"] != token or not is_processing(row):
            raise ProjectError(409, "processing_expired", "The processing job expired. Start processing again.")
        return row

    def _renew(self, project_id: str, token: str) -> None:
        with self.database.write() as db:
            self._assert_owner(db, project_id, token)
            db.execute("UPDATE projects SET processing_until = ? WHERE id = ?", (time() + self.lease_s, project_id))

    def _parse(self, project_id: str, token: str, row: sqlite3.Row, cache_key: str) -> ManualContent:
        try:
            document, assets = self.processor.process(row["id"], row["filename"], row["media_type"],
                                                     self.files.get(row["blob"]))
        except ValueError as exc:
            raise ProjectError(422, "invalid_manual", str(exc), filename=row["filename"]) from exc
        with self.database.write() as db:
            self._assert_owner(db, project_id, token)
            db.execute("DELETE FROM manual_assets WHERE file_id = ?", (row["id"],))
            db.executemany("INSERT INTO manual_assets(id, file_id, blob) VALUES (?, ?, ?)",
                           ((asset_id, row["id"], self.files.put(binary)) for asset_id, binary in assets.items()))
            db.execute("UPDATE manual_files SET cache_key = ?, content = ? WHERE id = ?",
                       (cache_key, json_text(document.model_dump()), row["id"]))
        return document

    def process(self, project_id: str, request: ProcessRequest) -> ProcessResult:
        token = uuid.uuid4().hex
        with self.database.write() as db:
            row = project_row(db, project_id)
            require_idle(row)
            uploads = manual_rows(db, project_id)
            if not uploads:
                raise ProjectError(409, "no_manual_files", "Upload at least one manual file first.")
            db.execute("UPDATE projects SET processing_token = ?, processing_until = ? WHERE id = ?",
                       (token, time() + self.lease_s, project_id))

        try:
            documents, draft = [], None
            cache_key = self.processor.cache_key()
            for upload in uploads:
                if upload["cache_key"] == cache_key and upload["content"] and not request.refresh_documents:
                    documents.append(ManualContent.model_validate_json(upload["content"]))
                else:
                    self._renew(project_id, token)
                    documents.append(self._parse(project_id, token, upload, cache_key))
            if not request.generate_plan:
                analysis = ManualAnalysis(status="not_requested")
            elif row["plan"] and not request.replace_plan:
                analysis = ManualAnalysis(status="plan_exists", message="Use replace_plan to explicitly replace the draft.")
            else:
                draft, analysis = generate(self.llm, project_id, row["product"], documents,
                                           lambda asset_id: self.asset(project_id, asset_id),
                                           lambda: self._renew(project_id, token), self.max_vision_pages,
                                           self.max_context_chars)

            with self.database.write() as db:
                self._assert_owner(db, project_id, token)
                if draft:
                    write_plan(db, project_id, draft, "draft")
                # Preserve prior AI analysis when the request only reuses/rebuilds document content.
                saved_analysis = row["analysis"] if analysis.status in ("not_requested", "plan_exists") else None
                db.execute("""UPDATE projects SET analysis = ?, updated_at = ?, processing_token = NULL,
                              processing_until = NULL WHERE id = ?""",
                           (saved_analysis or json_text(analysis.model_dump()), timestamp(), project_id))
                result = ProcessResult(documents=documents, analysis=analysis,
                                       plan=plan_view(db, project_row(db, project_id)))
            return result
        except BaseException:
            try:
                with self.database.write() as db:
                    db.execute("""UPDATE projects SET processing_token = NULL, processing_until = NULL
                                  WHERE id = ? AND processing_token = ?""", (project_id, token))
            except sqlite3.Error:
                _LOG.warning("Processing claim could not be cleared and will expire", exc_info=True)
            raise
        finally:
            self.files.collect()
