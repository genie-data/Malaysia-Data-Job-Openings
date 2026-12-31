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
- **Seen, same `row_hash`:** update `last_seen`, set `missed_fetches = 0` and `is_active = true`.
- **Seen, different `row_hash`:** close the old version (set it as no longer current) and insert
  a new current version. This is done with the *union trick*: the incoming rows are unioned
  with a second copy that has a null merge key, so a single `MERGE` can both update the old row
  and insert the new one.
- **`WHEN NOT MATCHED BY SOURCE`:** a current, active posting missing from this fetch:
  - **complete fetch:** `missed_fetches + 1`, and `is_active = false` when it reaches 3
    (`MAX_MISSED_FETCHES`);
  - **incomplete fetch:** no change (the clause is left out of the `MERGE`).

New rows and new versions start with `missed_fetches = 0`.

**Complete vs incomplete fetch.** A fetch is incomplete if any search term saved fewer than half
its usual pages. Usual = the median pages for that term over up to 5 previous fetches. A term
with no files in a fetch counts as 0 pages, and the first fetch (no history) counts as complete.
Pages are counted from `source_file` in the **full** bronze table, not only the new dates,
because the median needs history.

Two flags matter: `is_current` marks the latest *version* of a posting, `is_active` marks
whether the posting is probably still *open*: it has not been missing from 3 complete fetches
in a row.

### Result

On the 25 and 28 November replay: 297 distinct postings, 297 current versions, 197 still
active (old one-miss rule), and one extra version (an `htidocid` collision, `INX65`).

Replay of 25 November to 28 December with the missed-fetches rule: 920 distinct postings, 342
active (160 under the old one-miss rule). Incomplete fetches: 1, 4, 7, 13 and 16 December.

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

**Inactive after 3 missed complete fetches, not 1.** Google's results vary between fetches, so
many postings missing from one fetch are still open. Under the old one-miss rule only 160 of 920
postings were active on 28 December; with 3 misses it is 342. Fetches where a term saved far
fewer pages than usual are skipped for counting, because fewer pages means fewer postings were
shown at all. The trade-off: a closed posting stays active for about 9 more days (3 fetches
at one every 3 days), longer if incomplete fetches fall in between.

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
- **`is_active` lags reality** by up to 3 complete fetches (see design choices). It is a best
  estimate of "still open", not a live status.
- **Removing a search term** from `config/search_terms.yaml` makes it count as 0 pages, so the
  next few fetches are marked incomplete until its old pages drop out of the 5-fetch median.

## Rebuilding from bronze

Needed when `row_hash` / `dedup_key` change, or when silver gains a column (such as
`missed_fetches`): `CREATE TABLE IF NOT EXISTS` does not add columns to an existing table, and
section 6 fails with "rebuild it from bronze" until you do.

1. Pause the Job's schedule so it does not run mid-rebuild.
2. Pull the latest code into the prod Git folder.
3. Keep a copy: `CREATE TABLE workspace.jobs.silver_postings_backup DEEP CLONE workspace.jobs.silver_postings`.
4. `DROP TABLE workspace.jobs.silver_postings`.
5. Run `silver_postings` top to bottom: it recreates the table and replays every fetch date
   in bronze, oldest first. Section 8 must pass.
6. Run `gold_postings`, `gold_tools` and `gold_aggregates` (gold is fully rebuilt each run).
7. Resume the schedule. Drop the backup once the next scheduled run is green.

## Checking it works

- Re-running with no new bronze data exits in section 2 with "no new data".
- Section 8 asserts the rules and fails the run (and so the Job) if any break: no NULL
  `htidocid`, exactly one current version per posting, `valid_to` is NULL exactly on
  current rows, and no active current row has `missed_fetches` of 3 or more.
- `silver/silver_checks` (run by hand) shows which fields differ between a posting's versions.
- Rows with more than one version should differ in `row_hash`, and the differing fields should
  be real content changes, not job-board noise.
