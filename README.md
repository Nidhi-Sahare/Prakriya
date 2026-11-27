# Prakriya · प्रक्रिया

Prakriya turns furniture manuals into editable assembly plans and guides you through each approved step. It saves the manual, page diagrams, plan, and session history to a local workspace so you can pick up where you left off.

[Try Prakriya live on Railway](https://prakriya-production.up.railway.app/)

## What you can do

- Upload PDF manuals or images, inspect the extracted text and diagrams, and link steps to the original pages.
- Write or edit a plan, mark it reviewed, and approve it before starting a build. You can pause, resume, undo, and confirm steps manually.
- Read instructions aloud, use browser speech commands where supported, or keep a local camera preview open.
- Try a scripted build, watch attributed reference footage, or inspect a saved pose and progress trace in Motion Lab.

![Prakriya workspace with reference builds and an empty project list](docs/workspace.png)

## Run locally

Use **Python 3.12 (64-bit)**, **SQLite 3.38+**, and **Node.js 24.15+** in the Node 24 line. Run the commands from the repository root.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-product.txt -r requirements-dev.txt
npm.cmd ci
npm.cmd run dev
```

**Linux or macOS**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-product.txt -r requirements-dev.txt
npm ci
npm run dev
```

Open [the local workspace](http://127.0.0.1:5173), or use the address printed by Vite. The launcher starts FastAPI with the checkout's virtual environment and proxies same-origin API requests through Vite. Stop both processes with Ctrl+C.

To start the backend and frontend separately, use the virtual environment's Python:

```bash
python -m uvicorn prakriya.api.app:app --host 127.0.0.1 --port 8000
npx vite
```

The API reference is at [FastAPI docs](http://127.0.0.1:8000/docs) when using port 8000. The development API has no sign-in and binds to loopback by default.

## Start a build

1. Open **Workspace**, create a project, and upload the relevant pages.
2. Open **Manuals** to process the upload and inspect the text and diagrams. Edit the plan, add page references, and review and approve it.
3. Choose **Start guided build**. Work from the approved plan and confirm each step. Reopen the project to resume a saved session.

The **Side Table**, **Shoe Rack**, and **Bookshelf** guided demos use scripted observations. The reference library holds separate recordings of a **LACK Side Table**, **LACK Coffee Table**, and **KALLAX Drawer**. The recordings are independent of the scripted plans. The saved PAPNet example plays a 622-sample pose trace without running inference. See [demo workflows, data sources, and licenses](docs/FRONTEND.md).

## Optional OCR and plan drafting

Install the [Tesseract executable and English language data](https://tesseract-ocr.github.io/tessdoc/Installation.html) for OCR on scanned pages and images. Set the executable or language under `ocr` in [configs/prakriya.yaml](configs/prakriya.yaml) if needed. PDFs with embedded text and manual plan editing work without Tesseract.

For assisted drafting, install [Ollama](https://ollama.com/download), pull a suitable model, and set `llm.text_model` or `llm.vision_model` in the same file. Review every generated plan against the manual before approving it.

## Optional video analysis

Motion Lab can analyze uploaded recordings for pose and movement with MediaPipe. Install the optional dependencies into the same virtual environment:

```bash
python -m pip install -r requirements-vision.txt
python -m pip install 'torch==2.9.1' --index-url https://download.pytorch.org/whl/cpu
```

Use the CPU PyTorch command on supported Windows and Linux platforms. On macOS, install a compatible PyTorch build for your machine using the [PyTorch installation guide](https://pytorch.org/get-started/locally/). Check wheel availability for your platform if pip cannot install a pinned vision dependency.

To enable task-specific PAPNet estimates, obtain the authorized original bundle from the project maintainer. Put `seed_0.pt` through `seed_4.pt` in `models/stepsense_v1/`, beside the included model card and calibration. Use the file hashes in the model card to verify the weights. A fresh source checkout supports the built-in demos and movement analysis without those weights. Check `/api/vision/status` for runtime and normally available task categories.

Task-specific progress is available for KALLAX Shelf Drawer, LACK Coffee Table, LACK Side Table, and LACK TV Bench with the bundle installed. Progress measures agreement with an annotation-derived research target. Keep manual step confirmation and physical checks separate. The live camera is a preview and stays on the device. Browser speech recognition, speech playback, and camera access depend on the browser and its permissions.

## Architecture and configuration

React, Vite, and Three.js provide the browser workspace. FastAPI coordinates document extraction, plan review, and a resumable assembly state machine backed by SQLite. Uploaded files and derived images use filesystem storage. The StepSense adapter supplies optional MediaPipe and PyTorch inference and caches video results by content and task.

| Path or setting | Purpose |
| --- | --- |
| `frontend/` | React UI, reference media, and component tests |
| `prakriya/` | API, manual processing, assembly engine, and persistence |
| `stepsense/` | Inference modules used by the product |
| `models/stepsense_v1/` | Model card, calibration, and install location for checkpoint binaries |
| `configs/`, `examples/` | YAML settings and a scripted sample plan |
| `tests/`, `scripts/`, `docs/` | Backend tests, launch tools, and technical documentation |
| `data/prakriya/` | Local SQLite databases, uploaded manuals, and derived project assets |
| `PRAKRIYA_PYTHON` | Python executable used by the dev launcher and HTTP workflow check |
| `PRAKRIYA_API_TARGET` | Point Vite at a separately running backend |
| `PRAKRIYA_WEB_HOST`, `PORT` | Development frontend binding and port |

See [manual processing](docs/PROJECT_MANUALS.md), [the assembly engine](docs/ASSEMBLY_ENGINE.md), and [SQLite persistence](docs/SESSION_PERSISTENCE.md) for implementation details.

## Test and build

```bash
python -m pytest
npm test
npm run test:integration
npm run build
```

Use the virtual environment's Python for pytest. Point `PRAKRIYA_PYTHON` at that executable if the HTTP workflow script cannot find it. Vision integration tests need the optional runtime, and two tests also need the original checkpoints.

The frontend build writes to `frontend/dist/`. The [Railway deployment guide](docs/RAILWAY.md) covers Docker, same-origin serving, a persistent volume, production environment variables, and installing the local model files before building. Hosted workspaces are browser-cookie scoped and have no cross-device account recovery. IKEA ASM reference media is attributed and intended for non-commercial research or education.
