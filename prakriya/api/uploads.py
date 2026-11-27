"""Bounded multipart parsing for manual uploads, including chunked requests."""
from fastapi import Request
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from prakriya.projects.errors import ProjectError


class UploadTooLarge(MultiPartException):
    pass


class ManualMultipart(MultiPartParser):
    def __init__(self, request: Request, max_file_bytes: int, max_request_bytes: int, max_files: int):
        super().__init__(request.headers, self.bounded_stream(request, max_request_bytes), max_files=max_files,
                         max_fields=0)
        self.max_file_bytes = max_file_bytes
        self.part_size = 0
        self.finished = False

    @staticmethod
    async def bounded_stream(request: Request, limit: int):
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise UploadTooLarge("The multipart request exceeds the size limit.")
            yield chunk

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self.part_size = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.part_size += end - start
        if self.part_size > self.max_file_bytes:
            raise UploadTooLarge("An uploaded file exceeds the size limit.")
        super().on_part_data(data, start, end)

    def on_end(self) -> None:
        self.finished = True

    async def parse(self):
        try:
            form = await super().parse()
            if not self.finished:
                raise MultiPartException("Incomplete multipart upload.")
            return form
        except BaseException:
            # The parent parser closes files for MultiPartException. Other parse errors need the same cleanup.
            for file in self._files_to_close_on_error:
                file.close()
            raise


async def manual_uploads(request: Request, max_file_bytes: int, max_request_bytes: int,
                         max_files: int) -> list[tuple[str, str | None, bytes]]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise ProjectError(415, "multipart_required", "Send a multipart form with repeated files fields.")
    length = request.headers.get("content-length")
    if length and length.isdecimal() and int(length) > max_request_bytes:
        raise ProjectError(413, "upload_too_large", "The multipart request exceeds the size limit.")
    try:
        form = await ManualMultipart(request, max_file_bytes, max_request_bytes, max_files).parse()
    except UploadTooLarge as exc:
        raise ProjectError(413, "upload_too_large", exc.message) from exc
    except (MultiPartException, MultipartParseError, ValueError) as exc:
        raise ProjectError(400, "invalid_multipart", "Malformed multipart upload or too many fields/files.") from exc
    try:
        parts = form.multi_items()
        if not parts or any(name != "files" or not isinstance(file, UploadFile) for name, file in parts):
            raise ProjectError(422, "manual_files_required", "Use the files field for each required file.")
        return [(file.filename or "", file.content_type, await file.read()) for _, file in parts]
    finally:
        await form.close()
