# Assembly engine (Unit 2)

A deterministic, model-independent state machine that follows a manual-derived plan using **observations** (a verb,
a confidence and a time) and **user commands**. It loads no model, reads no camera and never reads the clock: all
time comes from observation timestamps, so any simulated session replays identically.

Code: `prakriya/assembly/` (`config`, `matcher`, `guidance`, `session`, `history`, `engine`, `simulation`) and
`prakriya/api/routes/assembly.py`. Run the demo: `python examples/simulate_session.py`.

## What it can and cannot infer

| It can | It cannot |
|---|---|
| Say that a *sustained, confident* run of a named action was observed | Say a part was attached, a screw is tight, or a step is physically complete |
| Notice that observed actions satisfy a step's expected-action list ("appears complete") | Complete or skip a step by itself: **only the user does that** |
| Notice an action that belongs later in the plan, or comes before one the manual needs first | Tell which part was handled, or which of several similar steps (e.g. four legs) an action belongs to |
| Say it can't identify an action, or can't see the user | Distinguish actions the vocabulary cannot name (they are `other`) |
| Offer help after a long stretch with no credited action | Know *why* the user stopped (no claims about confusion, difficulty or skill) |

"Session completed" means every step was confirmed (or explicitly skipped) **by the user**.

## Observation pipeline

1. **Classify** each observation: `low_tracking` (tracking quality < `min_tracking_quality`), `low_confidence`
   (< `min_confidence`), `ambiguous` (top − runner-up < `ambiguity_margin`), `idle` (confident `none`), `unknown`
   (confident `other`) or `action`. Only `action` is evidence.
2. **Runs.** Consecutive usable observations of one verb form a run. A run yields **one occurrence** once it reaches
   `min_run_observations`, and becomes *sustained* at `correction_min_run_observations`. Unusable observations neither
   extend nor break a run (until `max_gap_s`); a confident idle, a confident unknown or a different verb ends it. So a
   long continuous motion counts once, and repeated actions (four legs) are separated by idle moments.
3. **Match** the occurrence against the current step (`matcher.match`):
   * `credit` — counts toward an expected action (verb or one of its `alternatives`). Needs
     `min_occurrences × repeat_count` occurrences per action. Optional actions are credited but never required.
   * `extra` — repeats an already satisfied action: recorded, not counted.
   * `out_of_order` — an ordered step requires another action first. Not credited.
   * `no_match` — not part of this step. If the step is in an `order_group` and a sibling step can take it, focus
     switches to that sibling; otherwise it is a *misfit*.
4. **Corrections** (order / later step / unrelated) are issued only when a misfit run becomes *sustained*, and are
   rate-limited per kind (`guidance_cooldown_s`). Wording is hedged ("I'm seeing…", "If that's intentional…").
5. **Notices** with their own timers: unclear observations (`unclear_notice_s`), poor tracking
   (`low_tracking_notice_s`), no credited action (`stuck_after_s`), unanswered confirmation (`confirm_reprompt_s`).

Every decision records a `decision` code and a human-readable `reason`; every guidance message carries `reason` and
`evidence`. Thresholds live in `configs/prakriya.yaml` (`assembly:`) and can be overridden per session.

## States

Session: `idle → active ⇄ paused`, `active → completed`; `reset` returns any state to `idle`.

Step: `pending`, `active`, `appears_complete`, `needs_confirmation`, `completed`, `skipped`.
* `appears_complete`: all required expected actions observed; **physically unverified**; waiting for the user.
* `needs_confirmation`: the step has no required expected action (or only optional ones), so the engine cannot judge
  it; the user must say when it is done. Observations never change such a step.

## Command semantics

| Command | Allowed when | Effect |
|---|---|---|
| `start` | session `idle` | session `active`; first available step becomes current; reads its instruction |
| `observe` | `active` (ignored with `accepted=false` when `paused`/`completed`; refused when `idle`) | see pipeline; timestamps must not decrease (otherwise 422, nothing applied) |
| `confirm` | `active` and step is `appears_complete` or `needs_confirmation` | step `completed`; next available step (by plan order, prerequisites done) becomes current; or session `completed` |
| `next` | same as `confirm` | identical to `confirm` (voice-friendly alias). Refused on an unfinished step: use `skip` |
| `reject` | same as `confirm` | `appears_complete` → `active`, its evidence cleared, the running run consumed (fresh evidence needed). Manual step stays `needs_confirmation` |
| `skip` | `active`, step `active` or `needs_confirmation` (not `appears_complete`) | without acknowledgement: **warning only, nothing changes** (lists dependent steps). With acknowledgement: step `skipped`, counts as satisfied for prerequisites, advance |
| `back` | `active` or `completed`, at least one finished step | current step reset to `pending` with evidence cleared; the most recently finished (confirmed or skipped) step becomes `active` again with evidence cleared |
| `undo` | `active` or `completed`, history not empty | restores the state before the last `confirm`, `next`, `reject`, `skip`, `back` or *credited action* (depth `undo_depth`). A credited run that is undone cannot re-credit; only a new run can. Time never goes backwards; the event log is never erased |
| `pause` | `active` | session `paused`; observations ignored |
| `resume` | `paused` | `active`; timers and any in-progress run are reset; instruction repeated |
| `repeat` | `active` or `paused` | restates the current instruction, warnings, remaining expected actions; no state change |
| `reset` | any | back to `idle`: all progress, undo history and observation log cleared (event log keeps an audit entry) |

Refused commands raise `InvalidTransition` (HTTP 409 with a `code`) and change nothing.

## API (`/api/assembly`, documented at `/docs`)

`POST /sessions` · `GET /sessions/{id}` · `GET /sessions/{id}/events` · `DELETE /sessions/{id}` ·
`POST /sessions/{id}/{start|pause|resume|repeat|confirm|reject|next|back|undo|reset}` ·
`POST /sessions/{id}/skip` (`{"acknowledge": bool}`) · `POST /sessions/{id}/observations` (`{"observations": [...]}`).

Status codes: 201 created, 404 unknown session, 409 transition not allowed, 422 invalid plan / settings /
observation, 429 too many sessions, and 503 if database contention exceeds the SQLite timeout. Assembly sessions
survive server restarts. See [Session persistence](SESSION_PERSISTENCE.md) for the stored state and transaction behavior.

## Known limitations

* Simulated observations only; behaviour with a real perception model is untested (that is the integration unit).
* An action is credited to the *current* step, so identical actions in consecutive steps rely on the user's confirmations.
* No physical verification. Object / part recognition is future work.
* `order_group` focus switching is limited to steps whose prerequisites are done and whose verbs fit.
* Each API operation reconstructs its own engine from SQLite. Write transactions serialize read-modify-write operations
  across server workers.

Project sessions are created from approved plans and run through the same commands described above. See
[Projects, manuals and plan review](PROJECT_MANUALS.md) for creating and resuming project sessions.
