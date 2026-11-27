# Deploy Prakriya to Railway

The Linux Dockerfile builds the existing Vite application and serves it through the existing
FastAPI APIs on one HTTPS origin. One process shares the CPU MediaPipe/PAPNet runtime. The
image contains the three sample videos and saved pose demo. It also includes the five
trained checkpoints and calibration when built from a checkout with the model bundle installed. Tesseract English OCR is installed. The service verifies pose support and the model
bundle at startup before accepting traffic. Railway checks `/api/health`.

## Provision

Install the authorized PAPNet bundle using the [README](../README.md#optional-video-analysis) before building or uploading the Docker context. GitHub source checkouts omit checkpoint binaries. The default production entry point requires all five checkpoints.

1. Sign in to Railway. Use a workspace with an approved budget. A local run of the five-seed
   video pipeline peaked at 458 MiB RSS before accounting for concurrent web traffic and
   larger uploads. The free plan's 512 MB limit leaves little headroom. Start with at least
   2 GB for a public service and monitor real use. Test inference on the 1 GB trial tier
   before relying on it. [Railway pricing](https://railway.com/pricing).
2. Create an empty service, keep one replica, and attach a volume mounted at
   `/var/lib/prakriya`. Set a Railway usage limit before granting public access.
3. In the service's Networking settings, generate an HTTPS domain. Keep the generated
   `RAILWAY_PUBLIC_DOMAIN` or set `PRAKRIYA_PUBLIC_ORIGIN` to your custom HTTPS origin.
   Set a stable, randomly generated `PRAKRIYA_COOKIE_SECRET` (at least 32 characters) as a
   Railway secret. Never add this value to the repository. `PORT` comes from Railway.
4. From this repository's root, run `railway link` and select that service. Run
   `railway up --service <service-name>` to upload the checkout and wait for its build.
   A GitHub-only build requires a separate authorized mechanism to supply the checkpoints before building. For updates, rerun the same command and keep the
   volume and cookie secret. Use `railway logs` to inspect failed startups.
5. Open the public URL and confirm uploads, OCR, inference, and camera permission in HTTPS.
   Restart the service and retry with the same browser cookie to check that data persists.

## Persistent data and access

The mounted volume holds each browser's SQLite database and manual blobs, plus a shared
video result cache. Browsers receive separate signed 90-day cookies. Keep the cookie and
site origin to reopen a workspace. There is no sign-in, cross-device recovery, or account
migration. Retain the volume and back it up before updates. Back up both SQLite and the
corresponding manual blobs under the same snapshot. A volume-mounted service stays at one
replica and can briefly go offline when Railway replaces a deployment.

The public service starts with empty storage. The container image includes the bundled
sample data and no local project data or credentials. The frontend and API share one
origin. HTTPS cookies are HttpOnly and SameSite=Lax. The API rejects cross-origin changes,
restricts admitted hosts, and disables caching of API responses. The service admits one
upload or expensive operation at a time and stops accepting uploads when volume space is
low. Browser workspaces have no billing identity. Keep usage alerts and review disk usage
as public traffic grows.

## Optional AI drafts

PDF text, Tesseract OCR, manual plan entry and the genuine PAPNet video pipeline run in the
container. AI-drafted assembly plans additionally need an Ollama instance with suitable
models. To enable it, set `PRAKRIYA_OLLAMA_HOST`, `PRAKRIYA_OLLAMA_TEXT_MODEL`, and optionally
`PRAKRIYA_OLLAMA_VISION_MODEL` to a private service. Budget for its compute separately.
Manual page evidence is sent to the configured Ollama host during that workflow.

Camera and read-aloud depend on the visitor's HTTPS browser, permissions, and installed
speech voices. Use the included IKEA ASM reference material only for non-commercial research or education and retain its attribution. [IKEA ASM license](https://ikeaasm.github.io/#license)
