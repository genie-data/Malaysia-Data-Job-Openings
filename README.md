# Malaysia Data Jobs ELT

An ELT pipeline that collects Malaysian data job postings over time to answer one question:

> **Which data platforms, cloud services and tools are Malaysian companies hiring for, and how does that differ by role and seniority?**

It covers all data roles (data engineer, analyst, scientist, analytics engineer, BI developer, ML engineer), not just one, and keeps the history of every posting so trends can be measured as data accumulates.

The point of the project is twofold: produce an honest picture of the Malaysian data job market, and get hands-on with a real Databricks lakehouse (Spark, Delta Lake, Unity Catalog, Auto Loader, MERGE).

---

## Status

| Phase | What | Status |
|---|---|---|
| 0 | Fetcher + GitHub Actions schedule, raw JSON in git | ✅ Done |
| 1 | Databricks workspace, Git folder, bronze via Auto Loader | ✅ Done |
| 2 | Silver: parsing, deduplication, SCD2 history with MERGE | ✅ Done |
| 3 | Gold: tool vocabulary, role and seniority labels, aggregates | ✅ Done |
| 4 | Databricks Job running bronze → silver → gold end to end, plus a pipeline-health dashboard | ⏳ In progress (Job scheduled daily; health dashboard next) |
| 5 | Analytical dashboard + written findings | Planned |

Data so far: 3 fetches (25 Nov – 1 Dec 2026), **556 raw listings → 379 distinct postings → 340 distinct jobs**.

---

## Architecture

```
GitHub Actions (every 3 days, 09:00 MYT)
  └─ ingestion/fetch_jobs.py ── SerpApi Google Jobs API (location: Malaysia)
       └─ raw JSON committed to git: data/raw/YYYY-MM-DD/<term>_page_<N>.json   ← source of truth / backup
            └─ copied into a Unity Catalog Volume (/Volumes/workspace/jobs/raw/<date>/)

Databricks Free Edition (workspace.jobs schema)
  bronze   bronze_raw          Auto Loader, one row per API response file, raw JSON kept as text
  silver   silver_postings     one row per posting version (SCD2), stable key, typed and cleaned
  gold     dim_posting, dim_tool, posting_tools, agg_*   labels, quality flags, dashboard tables
  ops      pipeline_runs       one row per Job run: layer sizes, latest fetch date, freshness

Databricks Job malaysia-data-jobs-pipeline (daily, 11:00 MYT, from a prod Git folder of main)
  sync_raw → bronze → silver ─┬→ gold_postings ─┐
                              └→ gold_tools ────┴→ gold_aggregates → run_log
```

**ELT, not ETL:** data is loaded raw first and transformed inside the platform. Bronze keeps every API response unchanged; all interpretation happens in silver and gold, so any rule can be changed and the history replayed from bronze.

### Repository layout

```
.github/workflows/fetch.yml   scheduled fetch (GitHub Actions)
ingestion/fetch_jobs.py       SerpApi fetcher
config/
  search_terms.yaml           what to search for (input to the fetcher)
  tools.yaml                  tool vocabulary: what to look for in postings (gold)
  role_rules.yaml             role family + seniority rules (gold)
  source_filters.yaml         spam sources, "full description" threshold (gold)
data/raw/YYYY-MM-DD/          raw API responses, committed by the workflow
bronze/                       00_sync_raw (Git pull + Volume sync), bronze_layer (Auto Loader),
                              bronze_checks + design notes (bronze_README.md)
silver/                       silver_postings, silver_checks + design notes (silver_README.md)
gold/                         gold_postings, gold_tools, gold_aggregates, gold_checks,
                              Exploration_titles, findings_charts + design notes (gold_README.md)
docs/charts/                  findings charts (PNG), drawn by gold/findings_charts
ops/                          run_log (appends one row per Job run to pipeline_runs),
                              pipeline_health_dashboard.sql (dashboard datasets)

*_checks notebooks, Exploration_titles and findings_charts are run by hand; they are not part of the Job.
```

Layer-specific design notes: [`bronze/bronze_README.md`](bronze/bronze_README.md) · [`silver/silver_README.md`](silver/silver_README.md) · [`gold/gold_README.md`](gold/gold_README.md)

---

## Constraints

The design is shaped by these limits:

| Constraint | Effect on the design |
|---|---|
| **SerpApi free tier: 250 searches/month** | Hard cap of 25 API calls per run; runs every 3 days (~10 runs/month) |
| **Databricks Free Edition** | Restricted outbound internet, so the fetch runs *outside* Databricks. Inactive accounts may be deleted, so raw data is also kept in git |
| **Serverless compute only** | No cluster tuning; ANSI SQL mode is on (casting `""` to int raises an error rather than returning null, so code guards against it) |
| **Under 5 hours a week** | Fewer tools, small phases, deferred "nice to have" work |
| **Learning-focused** | Each layer is built and verified step by step, with exploration notebooks kept as evidence |
| **Windows + PowerShell, VS Code** | Local development setup |

---

## Design decisions, and how they changed

The final design is the result of several course corrections. Each one came from inspecting the real data rather than from assumptions.

### 1. Stack: from many tools to a Databricks-centred lakehouse

**Initial plan:** a scraper → DuckDB or Postgres → dbt for transforms → Dagster for orchestration.

**Changed to:** Databricks as the single platform. Delta Lake is the storage layer, Spark handles the transforms, and a Databricks Job handles scheduling.

**Why:** fewer tools to learn and maintain in under 5 hours a week, and deeper hands-on experience with Spark and Databricks, which appear in many Malaysian DE job ads (see findings). Postgres, DuckDB, dbt and Dagster were dropped.

### 2. Source: Google Jobs via SerpApi, fetched outside Databricks

Scraping job boards directly was replaced by the SerpApi Google Jobs API, which aggregates many boards in one structured feed. Because Free Edition limits outbound internet, the fetch runs in GitHub Actions and commits raw JSON to git. That gives a free scheduler, a versioned backup and a clear separation between *collect* and *process*.

### 3. Scope: collect broad, filter late

The project started as "junior data engineer jobs" and was widened to **all data roles**. The raw layer stores everything; roles are labelled later in gold. This lets the analysis compare roles (what do DE jobs ask for vs DA jobs?) instead of seeing only one slice.

### 4. Posting key: `job_id` turned out to be unstable

**Assumption:** SerpApi's `job_id` identifies a posting.

**What the data showed:** across two fetches, 385 rows had 385 different `job_id`s and *none* appeared on both dates, even though the same jobs clearly reappeared.

**Investigation:** `job_id` is URL-safe base64 of a small JSON object. Decoding it revealed an opaque token that changes on every fetch, and also a field called `htidocid`.

**Fix:** silver decodes `job_id` and uses **`htidocid`** as the posting key. It produced 297 distinct postings (against 296 distinct company + title + location combinations) and matched 67 postings across both dates. It isn't perfect (about 1 in 300 IDs maps to two different jobs), and that's documented in the silver notes.

### 5. Change detection: most "changes" were noise

Silver keeps history with **SCD2** (slowly changing dimension type 2: an edited posting gets a new version row instead of being overwritten). The first version hashed every business field. Replaying the first two batches produced 5 "changed" postings, and 4 of them were noise. Google had shown the same job from a different job board (`via`), and each board shows slightly different metadata (a salary present or missing, a schedule missing, whitespace moved around).

**Fix:**
- The hash covers only company, title, location and a whitespace-normalised description.
- Salary and schedule are **sticky**: a missing value keeps the last known one instead of creating a new version.

### 6. Re-runnable, in-order loading

Silver merges **one fetch date at a time, oldest first**, and only dates newer than what it already holds. Re-running it changes nothing. In-batch duplicates (the same posting found by several search terms) are resolved with a deterministic tie-break, so a re-run always picks the same row.

### 7. About a third of descriptions are summaries

Tool statistics looked low, and 64 postings matched no tool at all, including plain "Data Engineer" titles. The cause: aggregator boards (JobLeads, Trabajo.org, Jooble, Hiredly) give Google about 500-character rewritten summaries without the requirements list. Description length splits cleanly: 124 postings under 600 characters, 2 between 600 and 799, 253 at 800 or more.

**Fix:** a `has_full_description` flag (≥ 800 characters). Tool percentages use only full-description jobs as the denominator; role counts still use every posting, since a summary has a usable title.

### 8. Reposts: count jobs, not listings

The same job is often listed several times: by recruitment agencies, on several boards, or in several cities (one employer listed one job in five cities). In gold, a `job_key` (normalised company + title) merges these. **363 kept listings → 340 jobs (about 6% reposts)**, and every aggregate counts distinct jobs.

### 9. Roles: title rules first, description scoring deferred

The plan was to label roles from the job *description* rather than the title, since titles can mislead. Exploring the titles first showed that ordered title rules (first match wins, most specific first) already label **about 95%** of postings, and that the cases they get wrong are clear: semiconductor test or process roles, trainers and academics (excluded as `non_data`). Description-based scoring is planned for the remaining `unclear` titles, together with a hand-labelled check of the title rules.

### 10. Rules as configuration, not code

The tool vocabulary (82 tools: category, regex, parent ecosystem), the role and seniority rules, and the source filters live in YAML under `config/`. Every regex was spot-checked against real text before it was added (e.g. `Excel` excludes "**to excel** and serve", and `Oracle Database` excludes Oracle's business apps). A tool vocabulary was chosen over an LLM for transparency and repeatability. Watching for false positives (`R`, `SAS`, "spark", "excel") is part of the process.

---

## Data quality summary

| Issue | Size | Handling |
|---|---|---|
| Unstable `job_id` | Every row | Decode and use `htidocid` |
| Job-board metadata noise | 4 of 5 early "changes" | Narrower hash, sticky salary/schedule |
| Aggregator summaries | ~33% of postings | `has_full_description`; tool % denominator = full descriptions |
| Reposts | ~6% of listings | `job_key`; aggregates count distinct jobs |
| Not data roles | 11 postings | `non_data` title rule |
| Spam sources | 5 postings | `config/source_filters.yaml` |
| Non-Malaysian job with a Malaysian location | ≥1 | Not filterable cheaply; documented |

---

## Early findings

Based on 340 jobs from 3 fetches, of which 229 have full descriptions. These are early numbers; details are in [`gold/gold_README.md`](gold/gold_README.md).

- **SQL (68%) and Python (59%)** are the baseline for almost every data role.
- **The market is Microsoft-centred:** Microsoft tools appear in about half of all jobs and about three quarters of data analyst jobs. Power BI (37%) is well ahead of Tableau (21%), and Azure (22%) is ahead of AWS (15%) and GCP (10%).
- **Databricks (15%) leads the data platforms,** and Spark (21%) dominates processing.
- **GenAI is the top ML skill,** in about 40% of data scientist jobs.
- **Entry-level roles are scarce:** where seniority is stated, senior titles outnumber intern/junior roughly 4 to 1.

**Framing:** these numbers measure what companies **ask for in job ads**, not what they actually use, and only what Google Jobs returns for the configured search terms.

---

## How to run

### 1. Fetch locally (optional)

```powershell
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# Put your key in .env (gitignored):  SERPAPI_KEY=your_key
python ingestion/fetch_jobs.py
```

New files appear under `data/raw/<today>/`.

### 2. Scheduled fetch (GitHub Actions)

1. Add `SERPAPI_KEY` as a repository secret (Settings → Secrets and variables → Actions).
2. Allow the workflow to push commits (Settings → Actions → General → Workflow permissions → Read and write).
3. `.github/workflows/fetch.yml` runs every 3 days at 09:00 MYT. It can also be triggered manually from the Actions tab.

### 3. Databricks Job (daily, 11:00 MYT)

The Job `malaysia-data-jobs-pipeline` runs these notebooks on serverless compute, from a separate "prod" Git folder of this repo so edits in the dev folder never affect it. Its first task pulls that folder, so whatever is pushed to `main` runs on the next scheduled run. Max concurrent runs is 1 (no two runs merging into silver at once), and a failed run sends an email.

1. `bronze/00_sync_raw`: pulls this Git folder and copies new date folders into the Volume.
2. `bronze/bronze_layer`: Auto Loader into `bronze_raw` (+ assertions).
3. `silver/silver_postings`: merges only new fetch dates; exits early if none (+ assertions).
4. `gold/`: `gold_postings` and `gold_tools`, then `gold_aggregates` (+ assertions).
5. `ops/run_log`: appends one row to `pipeline_runs`, then fails the run if the newest fetch is more than 5 days old (the GitHub fetch has stopped).

On days without a new fetch, silver exits with "no new data" and gold is rebuilt from unchanged silver, so a re-run is always safe. To run by hand, run the notebooks in the order above.

Checks/exploration notebooks (`*_checks`) are run by hand and are not part of the Job.

---

## Known limitations

- **Hiring demand, not usage.** The numbers reflect what job ads ask for.
- **Coverage.** Limited to Google Jobs results for the configured search terms, from late November 2026.
- **Summaries.** About a third of postings can't contribute to tool statistics.
- **Rule-based labels.** Role labels are not yet checked against a hand-labelled sample.
- **Deduplication.** Some title variants of the same job are not merged.
- **Trends.** Monthly trends need several months of data before they mean anything.
- **No staging environment.** The Job runs whatever is on `main`; the assertions in each layer are the only guard against a bad push.

## Roadmap

- **Phase 4:**
  - ✅ Automate the raw-file upload (`bronze/00_sync_raw`).
  - ✅ Make silver parse only new bronze data (early exit when there is none).
  - ✅ Assertions in every layer, checks split into `*_checks` notebooks.
  - ✅ A Databricks Job: sync → bronze → silver → gold, daily at 11:00 MYT, with failure emails.
  - ✅ Run log (`ops/run_log` → `pipeline_runs`) with a data-freshness check.
  - A small health dashboard on `pipeline_runs`: last successful run, row counts per layer, latest fetch date, new postings per batch.
- **Phase 5:** the analytical dashboard, plus a written summary of findings.
- **Later:**
  - Description-based role scoring for `unclear` titles.
  - Hand-labelled evaluation of the role rules.
  - Salary parsing.
  - Possibly a chatbot over the findings.
