# Malaysia Data Jobs ELT

An ELT pipeline that collects Malaysian data job postings over time to answer one question:
**which data platforms, cloud services and tools are Malaysian companies hiring for?**

It is also a hands-on project for learning Databricks (Spark, Delta, Auto Loader, Unity Catalog)
and building a medallion (bronze / silver / gold) pipeline end to end.

> **Framing note.** This measures what companies *hire for*, not what they *use*. Job ads list
> aspirations, wish-lists and boilerplate, and not every team posts publicly. Every finding from
> this project should carry that caveat.

## Status

| Phase | What | Status |
|---|---|---|
| 0 | Fetcher + GitHub Actions schedule, raw JSON in git | Done |
| 1 | Databricks Free Edition, Git folder, upload step, bronze via Auto Loader | Done |
| 2 | Silver: parsing, dedup, SCD2 history with MERGE | Mostly done (incremental-run test pending) |
| 3 | Gold: tool vocabulary, explode/joins, counts by category | Not started |
| 4 | Databricks Jobs: bronze to gold scheduled end to end | Not started |
| 5 | Dashboard + written findings | Not started |

## Architecture

```
GitHub Actions (every 3 days, 09:00 MYT)
  -> fetch from SerpApi Google Jobs API (location: Malaysia)
  -> raw JSON committed to git: data/raw/YYYY-MM-DD/      (source of truth + backup)
  -> copied into Databricks Free Edition                  (manual step for now)

Databricks (catalog: workspace, schema: jobs)
  Volume `raw`  ->  Auto Loader  ->  bronze_raw        (raw Delta, one row per file)
                                 ->  silver_postings   (parsed, typed, deduplicated, SCD2)
                                 ->  gold              (planned: tool counts by category, role, month)
```

Layer docs:

- [Bronze layer](bronze/bronze_README.md): ingestion with Auto Loader
- [Silver layer](silver/silver_README.md): parsing, deduplication and SCD2 history
- [Gold layer](gold/gold_README.md): role labels, tool matching and aggregate tables

## Extraction (Phase 0)

`ingestion/fetch_jobs.py` calls the [SerpApi Google Jobs API](https://serpapi.com/google-jobs-api)
for each term in `config/search_terms.yaml` (location: Malaysia), follows pagination, and saves
each response **unchanged** to:

```
data/raw/YYYY-MM-DD/<term>_page_<N>.json
```

A GitHub Actions workflow (`.github/workflows/fetch.yml`) runs it every 3 days at 09:00 Malaysia
time and commits the new files back to the repo.

## Design choices

**ELT, not ETL: ingest broad, filter late.** The fetcher collects *all* data roles (data
engineer, analyst, scientist, analytics engineer, BI, ETL), not just junior DE roles. Raw data
is saved unchanged and every filtering decision happens later in Databricks. That way a changed
question never requires re-fetching data that has already expired from the job board.

**Git holds the raw files; Databricks holds the tables.** The fetch runs outside Databricks
because Free Edition restricts outbound internet access, and because inactive Free Edition
accounts may be deleted. Committing raw JSON to git makes the repo the durable source of truth:
the whole Databricks side can be rebuilt from it.

**Databricks-centred, few tools.** Delta is the storage layer and Databricks Jobs will handle
scheduling. Postgres/DuckDB, dbt and Dagster were considered and dropped to keep the tool count
low and the learning focused on Spark and Delta.

**Tool extraction without an LLM (Phase 3).** A curated YAML vocabulary (canonical name,
category, aliases, parent platform, e.g. BigQuery -> GCP) is matched against job descriptions.
This is deterministic, free and auditable. The known risks are false positives on short or
ambiguous names (R, Go, SAS, "spark") and alias sprawl, so matching rules will need care.

**Classify roles by description, not title.** Titles are misleading ("Data Analyst" roles that
are really engineering, and the reverse).

**Handle messy employers.** Recruitment agencies and "Confidential" employers are flagged, and
company-name variants are normalised, so one company is not counted as several.

**Budget guard.** The SerpApi free tier allows 250 searches per month. Each run is capped at
25 calls (6 terms × up to 4 pages = 24), which keeps a 3-day schedule (~10 runs a month)
inside the limit.

## Repository layout

```
.github/workflows/fetch.yml     scheduled fetch (every 3 days)
config/search_terms.yaml        search terms sent to the API
ingestion/fetch_jobs.py         fetcher
data/raw/YYYY-MM-DD/            raw API responses, one folder per fetch date
bronze/bronze_README.md         bronze layer notes
silver/silver_README.md         silver layer notes
gold/gold_README.md             gold layer notes
requirements.txt
```

Databricks notebooks (bronze, silver, gold) live in the Git folder linked to this repo.

## Run the fetcher locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Put your key in .env (gitignored):  SERPAPI_KEY=your_key
python ingestion/fetch_jobs.py
```

Check that `data/raw/<today>/` appears.

## Set up GitHub Actions

1. Push this repo to GitHub.
2. Go to **Settings → Secrets and variables → Actions** and add a secret named `SERPAPI_KEY`.
3. Trigger a first run from the **Actions** tab ("Run workflow").

## Known limitations and open items

- Upload from GitHub Actions to the Databricks Volume is still manual (the Files API / token
  approach is deferred).
- Late-arriving batches (older than the newest processed date) are skipped by the silver loop.
- Salary is stored as free text; numeric parsing is deferred.
- Posting IDs can collide (1 in 297 so far). A fallback key of (id, company) is ready if this grows.
- Many postings carry only a relative posting time ("3 days ago"), so posting dates are approximate.
