# Silver layer: design notes

**Table:** `workspace.jobs.silver_postings`
**Job:** turn raw API responses into one clean, typed table of job postings that keeps their
history over time (SCD2).

**SCD2 (Slowly Changing Dimension, type 2):** instead of overwriting a record when it changes,
keep the old version and add a new row, each with validity dates, so you can see what a posting
looked like at any point.

## How it works

```
bronze_raw
  -> staging:  parse JSON, explode to one row per posting, derive fields
  -> dedup:    one row per (htidocid, fetch_date)
  -> MERGE:    SCD2 upsert into silver_postings, one fetch date at a time, oldest first
```

### 1. Staging

- `from_json` + `explode` turn each file's jobs array into one row per posting.
- **Key:** `htidocid`, decoded from the base64-encoded `job_id`. See the design choices below
  for why not `job_id` itself.
- **posted_date_approx:** computed from relative text such as "3 days ago" and the fetch date.
  About a quarter of rows (98 of 385) have no posting time at all, so this is null for them.
- **salary:** taken from the main field, falling back to the `extensions` list when absent.
- **work_from_home:** a boolean flag derived from the same data.
- **In-batch dedup:** the same posting often appears under several search terms in one fetch.
  One row is kept per (`htidocid`, `fetch_date`), chosen by a deterministic tie-break so
  re-runs give the same answer.
- **row_hash:** a hash of `company_name`, `title`, `location` and the whitespace-normalised
  `description`. A different hash means the posting really changed.
- **dedup_key:** supports the in-batch dedup above.

### 2. MERGE per fetch date

Dates are processed oldest first, and only dates greater than `max(last_seen)` in silver are
processed. For each date:

- **Not seen before:** insert as a new current version.
- **Seen, same `row_hash`:** just update `last_seen`.
- **Seen, different `row_hash`:** close the old version (set it as no longer current) and insert
  a new current version. This is done with the *union trick*: the incoming rows are unioned
  with a second copy that has a null merge key, so a single `MERGE` can both update the old row
  and insert the new one.
- **`WHEN NOT MATCHED BY SOURCE`:** a current posting missing from this fetch gets
  `is_active = false`.

Two flags matter: `is_current` marks the latest *version* of a posting, `is_active` marks
whether the posting was still *present* in the latest fetch.

### Result

On the 25 and 28 November replay: 297 distinct postings, 297 current versions, 197 still
active, and one extra version (an `htidocid` collision, `INX65`).

## Design choices

**Key on `htidocid`, not `job_id`.** The raw `job_id` is not stable across fetches, so using it
would have produced a "new" posting on every run. The base64 payload contains a stable
`htidocid` that does persist.

**Hash only what defines a real change.** `row_hash` covers company, title, location and
description. `salary` and `schedule_type` are deliberately *not* hashed and are **sticky**:
`coalesce(new, existing)`, so a fetch that drops the value does not erase what we knew. This
came from the first replay, where 4 of 5 detected "changes" were noise from the job-board name
(`via`) changing between fetches. Without this choice the history would be mostly false versions.

**Whitespace-normalise the description before hashing.** Cosmetic differences in spacing should
not create versions.

**Deterministic dedup tie-break.** If the same posting appears twice in a batch, which copy
survives must not depend on file order, otherwise `row_hash` flips between runs and creates
phantom versions.

**One fetch date per MERGE, oldest first.** SCD2 validity dates only make sense if history is
applied in time order. Processing a single date at a time also keeps each `MERGE` simple and
makes the job restartable.

**Only process dates newer than `max(last_seen)`.** This makes the loop idempotent: running it
again with no new bronze data processes nothing. The trade-off is that a batch older than the
newest processed date is skipped (see limitations).

**Silver stays faithful; analysis choices wait for gold.** Silver keeps parsed text and typed
fields. Tool extraction, role classification and company-name normalisation are gold-layer
concerns so they can change without rebuilding history.

**`is_active` is separate from SCD2 versioning.** A posting disappearing is a lifecycle event,
not a content change, so it flips a flag rather than adding a version. This also gives posting
duration for later analysis.

## Known limitations

- **Late-arriving batches** (older than `max(last_seen)`) are skipped by the loop. Fixing this
  would need a backfill mode that rebuilds from the affected date.
- **Salary** is free text; numeric parsing and currency handling are deferred.
- **`htidocid` collisions:** 1 of 297 so far. If this grows, switch the key to
  (`htidocid`, `company_name`).
- **Approximate posting dates** where only relative text exists, and none for ~25% of rows.
- **Incremental runs:** section 2 parses only bronze fetch dates newer than `max(last_seen)`.
  With nothing new, the notebook exits early with `dbutils.notebook.exit("no new data")`,
  which counts as a successful run.

## Checking it works

- Re-running with no new bronze data exits in section 2 with "no new data".
- Section 8 asserts the rules and fails the run (and so the Job) if any break: no NULL
  `htidocid`, exactly one current version per posting, and `valid_to` is NULL exactly on
  current rows.
- `silver/silver_checks` (run by hand) shows which fields differ between a posting's versions.
- Rows with more than one version should differ in `row_hash`, and the differing fields should
  be real content changes, not job-board noise.
