# Bronze layer

**Table:** `workspace.jobs.bronze_raw`
**Job:** keep an exact, replayable copy of what the API returned, and nothing more.

## How it works

```
git: data/raw/<date>/*.json
        |  Pull in the Databricks Git folder, then copy missing date folders
        v
Volume: /Volumes/workspace/jobs/raw/<date>/*.json
        |  Auto Loader (cloudFiles, json, multiLine=true, trigger availableNow)
        v
Delta table: workspace.jobs.bronze_raw
```

### 1. Sync raw files (`00_sync_raw`, first task of the Job)

1. Pulls the Git folder the notebook runs from (Databricks SDK `repos.update`, the same as
   clicking **Pull**), so the newest `data/raw/<date>/` folders appear.
2. Lists the dates already in the Volume and copies any date folder that is missing
   (`shutil.copytree`). Folders that already exist are skipped, so the step is safe to repeat.

### 2. Ingest with Auto Loader

Auto Loader (the `cloudFiles` source) watches the Volume and ingests only files it has not seen
before. Settings:

- `cloudFiles.format = json`, with `multiLine = true`, because each API response is one
  pretty-printed JSON document, not one JSON object per line.
- `trigger(availableNow=True)`: process everything new, then stop. This behaves like a batch job
  (cheap, schedulable) while keeping Auto Loader's incremental file tracking.
- A checkpoint location in the separate `checkpoints` Volume stores which files are done.

Two columns are added at ingest: `source_file` (from `_metadata.file_path`) and `ingested_at`
(load timestamp).

### Result

One row per raw file. Verified on the first two batches: 42 rows from 42 distinct files, empty
`_rescued_data`, and re-running Auto Loader leaves the row count unchanged (idempotent).

## Design choices

**Bronze stays raw.** No parsing, renaming, typing or filtering. If a silver bug is found, or a
new question needs a field that was ignored, the data is still here. Interpretation belongs in
silver.

**One row per file, nested payload kept whole.** The API response is a nested structure, and
flattening it at this stage would bake in assumptions. Silver does the explode.

**Auto Loader instead of a hand-written "which files are new" loop.** It tracks processed files
in the checkpoint, so re-runs and overlapping uploads do not create duplicates. This is what
makes the upload step safe to run repeatedly, and it is the same pattern production pipelines use.

**Provenance columns.** `source_file` and `ingested_at` make it possible to trace any downstream
row back to the exact raw file and load time, which matters for debugging and for the SCD2 history
in silver.

**Checkpoints live in their own Volume.** If checkpoint state sat inside `raw/`, Auto Loader would
try to ingest its own bookkeeping files. Separate Volumes keep landing data and pipeline state
apart.

**`_rescued_data` as a schema-drift alarm.** Auto Loader puts fields that do not match the
inferred schema into this column instead of dropping them. It is empty today; a non-empty value
means the API response shape changed and silver needs attention.

**Git copy plus Volume copy is deliberate duplication.** Git is the durable backup (Free Edition
accounts can be deleted when inactive); the Volume is the working copy Spark reads from.

## Known limitations

- New data reaches the Volume only when the Job runs (daily, 11:00 MYT), not the moment GitHub
  Actions commits it.
- Bronze is append-only and keeps every file ever loaded, including repeat postings across fetches.
  Deduplication and history are handled in silver.

## Checking it works

Section 3 of `bronze_layer` asserts the first and third points below, so a failure stops the Job.

- `SELECT COUNT(*), COUNT(DISTINCT source_file) FROM workspace.jobs.bronze_raw` should match.
- Re-run the Auto Loader cell: the count must not change.
- `_rescued_data IS NOT NULL` should return no rows.

Payload peeks and schema inference are in `bronze_checks` (run by hand).
