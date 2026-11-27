# Frontend workflow and recorded media

The frontend uses React, Vite, locally bundled fonts, Lucide, and Three.js. The landing page draws the pixel workshop
on a local canvas. Play, pause, replay, and the optional sound control are independent of project and assembly
state. Sound starts muted, and the animation starts paused when reduced motion is requested. Start building
moves focus to the live workspace, which uses the same dashboard as the direct workspace route.

The camera preview, project workspace, assembly view, and Motion Lab are separate modules. API calls share one
client and use the same origin. The web app has no sign-in and is designed for local use.

## Project flow

Open the workspace, create a project, and upload PDF or image pages. Extract document content or request an
Ollama draft. View the embedded text, OCR and local model interpretations in the Manuals tab. In Assembly Plan,
edit the draft and source links, save changes, mark it reviewed, and approve it. Unsaved edits can also be
recovered in the current browser tab. Reload the saved revision to resolve a conflicting server update.

Start a guided build from an approved project. This opts in to manual confirmation by passing
`manual_only: true` to the existing project session route. The server makes action requirements optional in that
session snapshot and preserves the original approved project plan. Existing API clients keep their tracked mode by
default. The assembly detail screen reads `GET /api/assembly/sessions/{id}/plan` for the snapshot and loads the
original source diagrams when available. Session history and completed project filters use the persisted backend.

## Sample videos and guided builds

Each of the three **Sample builds** video cards opens a distinct IKEA ASM RGB recording.
Each card image is a single frame extracted from its own packaged video.

| Recording | Source scan | Bundled video | Still time in bundled video |
| --- | --- | --- | --- |
| White LACK side table | `Lack_Side_Table/0025_white_table_04_02_2019_08_20_13_45` | Full 1:39 assembly | 35.2 s |
| Black LACK coffee table | `Lack_Coffee_Table/0001_black_floor_01_01_2019_08_14_15_22` | 1:25–1:55 excerpt | 10.4 s |
| KALLAX drawer | `Kallax_Shelf_Drawer/0001_black_table_02_01_2019_08_16_14_00` | 0:08–0:37 excerpt | 17.6 s |

Each source is `dev3/images/scan_video.avi` from the
[IKEA ASM RGB mirror](https://huggingface.co/datasets/NeqCene/ikea_asm).
The source SHA-256 values, in table order, are
`f40ae86c477c87f64d59d7989049f50c7771ea0b3531352f58f1d1024be9c347`,
`640ddca34967cd821c56b53e90396ec3c407c543b78923153fbae9c0205ea1ed`, and
`f5b2e13b4bcadc5dbcd4ce40918ecb3a86758a626e56c09a49eca7beed5d9b26`.
The packaged H.264 recordings are resized and use 12.5 fps. The coffee table and drawer excerpts are cropped
around the work area. The card stills are resized to 400 × 225. Credit goes to Yizhak Ben-Shabat, Xin Yu,
Fatemehsadat Saleh, Dylan Campbell, Cristian Rodriguez-Opazo, Hongdong Li, and Stephen Gould (ANU / ACRV).
[IKEA ASM dataset and citation](https://ikeaasm.github.io/) ·
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).

The side-table recording plays independently of the scripted steps. Its optional overlay uses the 622 matching
dataset poses. The coffee-table and drawer previews show only footage.

**Try a guided build** opens the existing Side Table, Shoe Rack, and Bookshelf plans. These sessions run in the
assembly engine outside project history. A browser tab reuses its last session for each demo.
**Replay scripted observations** sends simulated actions to demonstrate engine matching.

The workshop example pairs a saved movement analysis with [Carpentry works creation process](https://commons.wikimedia.org/wiki/File:Carpentry_works_creation_process.webm) by Alvin Ategyeka. The clip is scaled and muted and is distributed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). To add a video with tracked landmarks, supply an MP4 or WebM clip and its
synchronized pose export. Set its key in `frontend/public/media/recordings.json` to an object like:

```json
{
  "video": "/media/lack-side-table-dev3.mp4",
  "poses": "/media/lack-side-table-dev3.poses.json"
}
```

The pose export is an object with a `frames` array sorted by strictly increasing timestamps. Each frame has
`t` in seconds from the start of the video and a `landmarks` array of 33 MediaPipe entries in original index order.
Each entry is `null` when missing or an object with normalized `x`, `y` and optional `visibility` in the
range zero to one. Retain the original video orientation and dimensions used to calculate the landmarks.
Motion Lab can show plain footage, landmark connections, and recent wrist trails. Camera preview in Assembly
Mode stays on the device and does not run live pose or action inference.

### Saved research demo

From Workspace or Motion Lab, select **Try saved AI analysis**. The player reconstructs the upper-body pose from
622 samples of the held-out IKEA ASM LACK side-table scan `0025_white_table_04_02_2019_08_20_13_45`, camera `dev3`.
The data asset `frontend/public/media/papnet-lack-side-table.json` records its cache input and checkpoint hashes.
The original StepSense cache was sampled at 6.25 Hz. Prakriya ran the configured five-seed PAPNet ensemble once on
the nine-joint pose sequence using `StepSenseAnalyzer.analyze_poses` and the bundle's calibration. The recorded
result is served as a static file. Playback makes no analysis request and needs no warmed cache or inference runtime.

The end estimate is about 91% on this example. The progress values are model estimates, and joint-coverage values
describe the pose input. The example contains no camera footage. It does not verify physical assembly or establish
model accuracy. The player credits the dataset authors and links to [IKEA ASM](https://ikeaasm.github.io/) and its
[CC BY-NC 4.0 license](https://creativecommons.org/licenses/by-nc/4.0/). Keep this asset in the non-commercial
research demo. Commercial use of the data requires separate permission from the dataset authors.

### Local StepSense analysis

With the vision dependencies and CPU PyTorch installed on the backend, open **Motion Lab → Analyze a local
video**. Choose one of the four supported furniture categories to run the configured PAPNet ensemble, or leave
the selection on **Movement analysis** for pose and movement analysis alone. The default bundle path is
`models/stepsense_v1` in `configs/prakriya.yaml`. Supply the five authorized checkpoint files separately as described in the README. The model card records the original full-run evaluation and
the provenance of the five supplied weights and calibration file. The reported progress metric measures
agreement with the dataset's procedural-progress proxy. Motion Lab results are informational. Assembly
step confirmation remains an explicit action in the assembly session.

Use `GET /api/vision/status` to check the available tasks and `GET /api/models?verify=true` to verify the
configured bundle. Repeated analyses of the same clip and task reuse the existing local video cache.

## Hands-free help

Use **Talk to Prakriya** to listen for one phrase on browsers with Web Speech recognition. Enable **Keep listening
between replies** before starting for continued hands-free use. The microphone pauses during spoken replies and
can be stopped from the same control. The **Voice guidance** toggle reads new instructions aloud as you advance.
You can also type a question or ask the browser to read the current step again. Browser recognition may use a remote service
provided by the browser. Microphone and camera access depend on browser permission and a secure context
(`localhost` qualifies in supported browsers). The app uses the approved step text, parts and hardware, tools,
warnings, and source links for contextual responses. It does not run a conversational model.

**Next step** explains what needs to happen before advancing. **Confirm step** is explicit and works only when
the engine is awaiting confirmation. Pause, resume and go back use the same backend commands as the buttons.
Physical correctness questions refer the user back to their manual. Text status indicates listening and speech playback.
