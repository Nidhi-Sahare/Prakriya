# Projects, manuals and plan review

## Persistence and file ownership

The API uses the same SQLite database for project settings, metadata, manual order, cached document content, current
plan and review status, AI analysis, and linked assembly sessions. Schema migration 2 adds those records and retains
version 1 sessions as standalone sessions. Projects show their latest session by update time, including the current
step and the counts of confirmed and skipped steps.

The default database is `data/prakriya/sessions.sqlite3` and the file root is `data/prakriya/projects/`. Configure
`storage.session_db` and `storage.project_files` independently, or change the base `storage.data_dir`. Relative
paths resolve from the repository root. A database-specific subdirectory holds originals and derivative JPEGs.
Back up the database and its corresponding file subdirectory together. For a live SQLite backup, use the SQLite
backup API or stop the service before copying its database and media together.

Uploads are bounded while parsing multipart data, and each item is checked against its extension, declared media
type, file signature, and parser. A failed upload batch leaves no published files. Physical blob names are generated
independently of original filenames. File access is scoped to the owning project. Project deletion cascades to its
manuals, assets, and linked sessions. SQLite commits removal of references before unreferenced bytes are deleted.
Unreferenced blobs from an interrupted write are collected at startup, and retries cannot delete files from another
database namespace.

## Document processing and AI

PyMuPDF reads pages in source order, extracts embedded text, renders each complete page, and extracts available
embedded raster images. The rendered page also preserves vector diagrams and arrows. Pillow validates single-frame
PNG and JPEG uploads and renders them for review. Thin-text PDF pages and image uploads use optional Tesseract OCR.
Page records identify the source file and one-based page number, and keep PDF text and OCR text in separate fields.
OCR status distinguishes disabled, unavailable, failed, empty, and extracted results. Each document's page cache is
reused across requests and restarts until the processing configuration changes or `refresh_documents` is requested.

When a vision model is configured, page images are sent to Ollama as visual evidence. Its interpretations are stored
separately from OCR and PDF text, with the model name and file and page references. Structured extraction combines
the available evidence and requests a schema-constrained Ollama response. The application validates the existing
Prakriya plan types and action vocabulary, checks file, page and diagram references, and flags unsupported or unclear
fields for review. The model's output is an unverified draft and user verification is recorded separately. An invalid
response or missing model leaves extracted documents and any previous plan available. AI output never replaces a
manual or approved plan without an explicit `replace_plan` request.

Processing runs in the request. A renewable database lease prevents overlapping jobs for a project while allowing
reads. A lease left by an interrupted process expires, after which the job can be retried from cached pages.

## Configure OCR and Ollama

On Debian or Ubuntu, install `tesseract-ocr` and the appropriate language packages, such as
`tesseract-ocr-eng`. On macOS, `brew install tesseract` installs the executable. On Windows, install a maintained
Tesseract build and add its executable to PATH or set an absolute path in `ocr.executable`. Verify language data
with `tesseract --list-langs`. Set `ocr.enabled: false` for extraction without OCR.
`manual.ocr_min_characters` sets the text threshold for attempting OCR on a PDF page.

Install Ollama and start it locally. For example:

```bash
ollama pull gemma3:4b
ollama list
```

Set the following in `configs/prakriya.yaml`. The vision model also handles structured extraction when
`text_model` is unset. If you configure a separate text model, pull that model separately.

```yaml
llm:
  provider: ollama
  host: http://127.0.0.1:11434
  text_model: null
  vision_model: gemma3:4b
  timeout_s: 120
  max_vision_pages: 16
  max_context_chars: 50000
```

No model downloads are required for project management, manual uploads, PDF parsing, or manual plan editing.
Tesseract needs the language data specified in `ocr.language`. Model suitability and response quality depend
on the exact model and the manual.

## Plan review

`PUT /api/projects/{id}/plan` saves a complete `AssemblyPlan` as a draft. The project assigns its own plan ID and
controls review status. Edit steps by adding, removing, or reordering entries in `steps`, keeping stable step IDs
and putting prerequisites before dependents. Parts, hardware and tools live in their own lists. Edit their IDs and
update step references in the same save. Expected actions and their alternatives use the Prakriya action vocabulary.
`orientation` records any orientation instruction. `source_refs` takes `file_id`, one-based `page`, and
optional `diagram_id`. Mark an individual step `user_verified` after checking its source.

Use the `revision` query parameter from the previous response on edits, review and approval to detect stale writes.
Structural errors such as missing or cyclic dependencies return `422`. Drafts show additional validation
issues. Review acknowledges uncertainties that require human judgment. Approval requires review and no unresolved
blocking issues. Replacing a draft or changing manual files requires a new review. Earlier sessions keep the
plan snapshot they started with.

## API routes

All project-relative routes below use `/api/projects/{id}` as their prefix. Interactive schemas are at `/docs`.

| Method and path | Result |
| --- | --- |
| `POST /api/projects`, `GET /api/projects` | Create or list projects |
| `GET /`, `PATCH /`, `DELETE /` | Read, update, or delete the project, using its prefix without a trailing slash |
| `GET /resume` | Project detail and latest session state |
| `GET /sessions`, `POST /sessions` | List linked sessions or create one from the approved plan |
| `POST /files`, `GET /files` | Upload repeated multipart `files` fields or list files in upload order |
| `GET /files/{file_id}`, `DELETE /files/{file_id}` | Read file metadata or delete the file and its assets |
| `GET /files/{file_id}/download` | Download the original file |
| `GET /diagrams/{asset_id}` | Fetch a JPEG page render or embedded image |
| `POST /process`, `GET /content` | Process manuals or retrieve saved content and analysis |
| `GET /plan`, `PUT /plan` | Read the plan and issues or save a draft |
| `POST /plan/review`, `POST /plan/approve` | Record review or approve an eligible draft |

`POST /process` accepts `generate_plan`, `replace_plan`, and `refresh_documents`. Check its
`analysis.status` for model availability, invalid output, or successful extraction. These outcomes can accompany
successful document processing. Manual files missing or corrupted after upload produce a processing error if
reprocessed. Existing assembly commands remain under `/api/assembly/sessions`. The legacy
`GET /api/plans/{plan_id}` returns stored project plans by their project ID and retains the earlier placeholder
response for unknown IDs.

## Limits

The default limits are 20 MiB per file, 48 MiB per request, 8 files per upload, 12 per project, and 40 pages per PDF.
Encrypted PDFs and animated images are unsupported. Large raster images, oversized embedded images, and excess
embedded images are subject to processing limits. Full page renders remain available for visual inspection.
The vision and text budgets may omit evidence, and Ollama can still misinterpret a correctly cited page. Review the
manual's instructions, labels, and warnings before approving. The API includes no graphical editor or authentication.
