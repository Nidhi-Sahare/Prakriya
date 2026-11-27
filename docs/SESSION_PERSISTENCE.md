# Session persistence

Prakriya uses Python's `sqlite3` module with SQLite 3.38 or newer and JSON functions enabled. The default database is
`data/prakriya/sessions.sqlite3`. Set `storage.session_db` in `configs/prakriya.yaml` to override the file. When that
setting is unset, the filename is placed under `storage.data_dir`. Relative paths resolve from the repository root.
Use a persistent local filesystem for the database and its SQLite WAL files.

## Stored state and recovery

The `sessions` table holds one row per session. Each row has a session ID, a snapshot format version, and a JSON
snapshot. The SQLite schema version is tracked separately with `PRAGMA user_version`. Ordered migrations run in
one transaction. The database schema is at version 2 and the session snapshot format remains at version 1. Startup rejects unsupported
versions. Migration 2 adds persistent projects, manual metadata, and nullable project references to existing sessions.
Standalone sessions retain their existing routes and state. See [Projects, manuals and plan review](PROJECT_MANUALS.md).

The snapshot contains the full assembly plan and the effective per-session configuration. It includes the lifecycle
status, current step, per-step records and action counts, completion method and trail, active observation run,
pending mismatch, session clock and all timers, guidance and cooldown timestamps, event history, recent observations
with their original input fields and decisions, observation count since reset, undo entries with their prior state
and consumed runs, and reset count. The plan is used to rebuild the step index, evaluation order, and validation issues.

The application reconstructs persisted sessions during startup to validate that they can be resumed. Each request
then reconstructs its own engine from the current committed snapshot, so workers and store instances see each
other's writes. New defaults in the YAML affect newly created sessions. Restored sessions keep their saved thresholds.
Observation timestamps still use the session clock, including after restart.

## Transactions and retention

Each operation opens and closes its own SQLite connection. WAL allows reads during a write transaction, and full
synchronous writes are enabled. Create, edit, and delete use `BEGIN IMMEDIATE`. An edit reads the latest snapshot,
runs the engine operation, and writes the replacement in the same transaction. If the engine, serialization, SQL,
or commit raises an error, the transaction rolls back. The request's engine is discarded. Writers wait up to ten
seconds for a lock before the API returns `503` with `Retry-After`. SQLite serializes writers across the database.

The existing 200-session limit applies across the database, including completed sessions. Deletion removes the session
and its history. Reset clears recent observations, the observation count, and undo entries, and retains the event
history. Observation and undo retention follow their configured bounds. Event history is unbounded, and each
mutation rewrites that session's snapshot. Sessions from releases that stored data exclusively in memory have no
database records to migrate.

## Unit 1 compatibility

`GET /api/models` lists optional local `model_card.json` metadata from `model.models_dir`, which defaults to
`models/`. With no cards it returns an empty list. With `verify=true`, listed cards return `verified: false` and
an explanation that standalone Prakriya cannot load or verify model weights. The route has no StepSense dependency.

`GET /api/plans/{plan_id}` returns a stored project plan by its project ID. Unknown IDs retain the original
`501` response. Sessions persist their own plan snapshot, including sessions created from a reviewed and approved plan.
