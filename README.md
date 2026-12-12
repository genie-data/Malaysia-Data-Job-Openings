# Malaysia Data Jobs ELT

**TL;DR**
- **Question:** which tools, platforms and clouds do Malaysian employers ask for in data jobs, and how does that differ by role and seniority?
- **Stack:** SerpApi + GitHub Actions → Databricks lakehouse (Auto Loader, Delta Lake, SCD2 `MERGE`, Unity Catalog), run daily as a Databricks Job with assertions in every layer and failure alerts.
- **Headline:** across 515 jobs, SQL (69%) and Python (59%) are the baseline and the market is Microsoft-centred (Power BI 38% vs Tableau 21%, Azure 25% vs AWS 18%); only 12% of data engineer jobs are open to juniors.
- **Read more:** [Architecture](#architecture) · [Findings](#findings) · [Data engineer deep dive](#data-engineer-deep-dive) · [Trade-offs and risks](#constraints-trade-offs-and-risks)

<img src="docs/charts/top_tools.png" alt="Most-requested tools in Malaysian data job ads" width="640">

---

An ELT pipeline that collects Malaysian data job postings over time to answer one question:

> **Which data platforms, cloud services and tools are Malaysian companies hiring for, and how does that differ by role and seniority?**

It covers all data roles (data engineer, analyst, scientist, analytics engineer, BI developer, ML engineer), not just one, and keeps the history of every posting so trends can be measured as data accumulates. A [data engineer deep dive](#data-engineer-deep-dive) looks at junior openings, pay, the core stack and which skills are rising or falling.

Ingestion runs in GitHub Actions; processing is a medallion lakehouse on Databricks (Auto Loader, Delta Lake, SCD2 `MERGE`, Unity Catalog) orchestrated by a daily Databricks Job. Every number in the findings can be traced back to a raw API response kept in git, and the whole lakehouse can be rebuilt by replaying it.

---

## Status

| Phase | What | Status |
|---|---|---|
| 0 | Fetcher + GitHub Actions schedule, raw JSON in git | ✅ Done |
| 1 | Databricks workspace, Git folder, bronze via Auto Loader | ✅ Done |
| 2 | Silver: parsing, deduplication, SCD2 history with MERGE | ✅ Done |
| 3 | Gold: tool vocabulary, role and seniority labels, aggregates | ✅ Done |
| 4 | Databricks Job running sync → bronze → silver → gold daily, assertions, run log, failure alerts | ✅ Done (health dashboard [on hold](#on-hold)) |
| 5 | Findings: charts + written summary, including a data engineer deep dive | ✅ First version (charts refreshed by hand as data grows) |

Data so far: 6 fetches (25 Nov – 10 Dec 2026), **1,063 raw listings → 609 distinct postings → 587 kept (spam and non-data titles removed) → 515 distinct jobs** (reposts merged), of which 353 have a full description.

---

## Architecture

```mermaid
flowchart TB
    subgraph GH["GitHub"]
        A["GitHub Actions<br/>every 3 days, 09:00 MYT"] --> B["ingestion/fetch_jobs.py<br/>SerpApi Google Jobs, max 24 calls"]
        B --> C[("data/raw/YYYY-MM-DD/*.json<br/>committed to git")]
    end

    subgraph JOB["Databricks Job: daily 11:00 MYT, serverless, runs from a prod Git folder"]
        D["sync_raw<br/>pull Git folder, copy new dates"] --> E[("Volume<br/>/Volumes/workspace/jobs/raw")]
        E --> F["bronze_layer<br/>Auto Loader, availableNow"] --> G[("bronze_raw")]
        G --> H["silver_postings<br/>parse, dedupe, SCD2 MERGE"] --> I[("silver_postings")]
        I --> J["gold_postings<br/>roles, seniority, quality flags"] --> L[("dim_posting")]
        I --> K["gold_tools<br/>tool regexes from config/"] --> M[("dim_tool<br/>posting_tools")]
        L --> N["gold_aggregates<br/>+ consistency checks"]
        M --> N
        N --> O[("agg_* tables")]
        O --> P["run_log<br/>freshness check"] --> Q[("pipeline_runs")]
    end

    C -. Git folder pull .-> D
    JOB -. any task fails .-> X["Failure email"]
    O --> R["gold/findings_charts<br/>run by hand"] --> S["docs/charts/*.png<br/>shown in this README"]
```

| Layer | Table | Grain | How it's built |
|---|---|---|---|
| Bronze | `bronze_raw` | One row per API response file, JSON kept as text | Auto Loader, append-only, checkpointed |
| Silver | `silver_postings` | One row per **version** of a posting (SCD2), keyed on `htidocid` | `MERGE`, one fetch date at a time, only new dates |
| Gold | `dim_posting` | One row per current posting, with role, seniority, `job_key` and quality flags | Rebuilt every run |
| Gold | `dim_tool`, `posting_tools` | Tool vocabulary; one row per posting × tool mentioned | Rebuilt every run |
| Gold | `agg_roles`, `agg_tools`, `agg_tools_by_role`, `agg_ecosystem`, `agg_tools_by_month` | Distinct jobs per role/seniority, tool shares overall, by role, by vendor and by month | Rebuilt every run |
| Ops | `pipeline_runs` | One row per Job run: layer sizes, latest fetch date, data age | Appended by `run_log` |

All tables live in the Unity Catalog schema `workspace.jobs`. Every task ends with assertions, so a broken layer fails the run instead of passing bad data downstream.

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
tests/                        pytest: config sanity checks and API-budget check (no Spark needed)
ops/                          run_log (appends one row per Job run to pipeline_runs),
                              pipeline_health_dashboard.sql (dashboard queries, on hold)

*_checks notebooks, Exploration_titles and findings_charts are run by hand; they are not part of the Job.
```

Layer-specific design notes: [`bronze/bronze_README.md`](bronze/bronze_README.md) · [`silver/silver_README.md`](silver/silver_README.md) · [`gold/gold_README.md`](gold/gold_README.md)

---

## Findings

Based on 515 distinct jobs from 6 fetches (25 Nov – 10 Dec 2026), 353 of them with a full description. Tool percentages are shares of **jobs with a full description** that mention the tool (summaries are too short to list tools; see [design decision 7](#7-about-a-third-of-descriptions-are-summaries)).

**Framing:** these numbers measure what companies **ask for in job ads**, not what they actually use, and only what Google Jobs returns for the configured search terms. Two weeks of data is a snapshot, not a trend.

### All data roles

- **Data engineer is the most advertised role** (169 jobs), ahead of data analyst (110), data scientist (101), analytics engineer (53) and BI developer (43).
- **SQL (69%) and Python (59%)** are the baseline: each appears in at least 4 in 10 jobs for every role in the heatmap below.
- **The market is Microsoft-centred:** Microsoft tools appear in half of all jobs. Power BI (38%) is well ahead of Tableau (21%), and Azure (25%) is ahead of AWS (18%) and GCP (13%).
- **Each role has a clear profile:** data analysts are asked for Power BI (58%) and Excel (49%); data scientists for Python (86%) and GenAI (34%); analytics engineers for SQL (82%), Spark (39%) and Databricks (33%); BI developers for SQL (86%), Power BI (64%) and Tableau (54%).
- **"Analytics engineer" titles look like data engineering:** they mention Spark (39%) and Databricks (33%) about as often as data engineer titles do (38% and 32%).
- **Entry-level titles are scarce:** where a title states a level, senior titles outnumber intern/junior roughly 4 to 1.
- **Recruitment agencies post a lot:** Michael Page, Randstad, Hays and Robert Walters are among the 15 biggest posters, next to Mastercard, Luxoft, EY, Grab and Shopee.

![Most-requested tools](docs/charts/top_tools.png)
![Jobs by role and seniority](docs/charts/roles_seniority.png)
![Which roles ask for which tools](docs/charts/tools_by_role.png)
![Vendor and cloud ecosystems](docs/charts/ecosystems.png)
![Who posts the most data jobs](docs/charts/companies.png)

### Data engineer deep dive

169 distinct data engineer jobs, 111 with a full description.

- **Only 12% are open to juniors** (21 of 169): 12 have an intern or junior title, and 9 have no level in the title but ask for 2 years of experience or less. A third have a senior or lead title, and another 27% have no level in the title but ask for 3+ years. See [design decision 12](#12-junior-friendly-reading-the-level-beyond-the-title) for how this is measured.
- **Pay:** 58 of 169 ads show a salary, and none of them is an intern or junior role, so entry-level pay can't be measured yet. Senior titles have a median of **RM 11.7k a month** (16 ads); jobs with no level in the title have a median of **RM 10.0k** (42 ads). Means and ranges are printed in the notebook.
- **Core stack:** SQL (78%), Python (54%), Azure (48%), Spark (38%), AWS (36%), Databricks (32%) and CI/CD (30%). Azure is the main cloud for data engineers, ahead of AWS (36%) and GCP (25%).
- **Rising and falling skills: no reliable trend yet.** This compares jobs posted before 28 Nov (48) with jobs posted from 28 Nov (63). Of the 12 biggest changes, only Docker, Kubernetes and Synapse pass the significance test, each down 12 percentage points. One fetch earlier, GCP, Kafka, AWS, Airflow and BigQuery also passed as falling; they no longer do, and Microsoft Fabric's rise has dropped out of the 12 biggest changes. Results that flip with one more fetch most likely reflect a short window and employers posting batches of similar ads, so the three remaining falls shouldn't be read as a market shift either.
- **Location:** 44% are in Kuala Lumpur (75), then Petaling Jaya (21); only 4% are marked work-from-home.

![Data engineer jobs open to juniors](docs/charts/de_junior_friendly.png)
![Data engineer pay by seniority](docs/charts/de_pay.png)
![The data engineer stack](docs/charts/de_core_stack.png)
![Rising and falling data engineer skills](docs/charts/de_skill_trends.png)
![Where the data engineer jobs are](docs/charts/de_locations.png)

---

## Constraints, trade-offs and risks

### Problems and workarounds

| Problem | Workaround |
|---|---|
| SerpApi free tier allows 250 searches a month | At most 24 calls per run, on days 1, 4, … 28 only: 10 runs × 24 = 240 calls a month |
| Databricks Free Edition restricts outbound internet, so it can't call the API | The fetch runs in GitHub Actions and commits raw JSON to git; Databricks reads it through a Git folder |
| Nothing pushes files from GitHub into Databricks | `bronze/00_sync_raw` pulls the Git folder through the Databricks SDK and copies new date folders into a Volume |
| Free Edition workspaces can be deleted when inactive | Git holds every raw response and all code; the lakehouse can be rebuilt by replaying bronze |
| SerpApi's `job_id` changes on every fetch | Silver decodes it and keys postings on the stable `htidocid` inside ([decision 4](#4-posting-key-job_id-turned-out-to-be-unstable)) |
| Aggregator boards supply ~500-character summaries without requirements | `has_full_description`; tool percentages use full-description jobs only ([decision 7](#7-about-a-third-of-descriptions-are-summaries)) |
| Serverless compute runs with ANSI SQL mode on | Casts are guarded (casting `""` to int raises an error instead of returning null) |
| Free Edition dashboards need a workspace login | Findings are published as PNG charts in the repo ([decision 11](#11-findings-as-charts-in-the-repo-not-a-databricks-dashboard)) |
| Editing notebooks in the folder the Job runs from could block its automatic pull | The Job runs from a separate prod Git folder that is never edited; changes go through `main` |

### Trade-offs

| Choice | Gained | Given up |
|---|---|---|
| One platform (Databricks) instead of dbt + an orchestrator + a warehouse | Storage, compute, governance and scheduling in one place, no glue between tools | dbt-style tests, docs and lineage; portability to other platforms |
| Fetch every 3 days, days 1–28 only | Stays inside the free quota | Gaps of 1–4 days; days 29–31 are never fetched; very short-lived postings can be missed |
| Raw JSON in git | Free, versioned, reproducible backup | The repo grows by about 1.2 MB per fetch (~180 MB a year); git isn't built for data |
| Regex tool vocabulary instead of an LLM | Transparent, repeatable, free | Unlisted tools are invisible; short names (`R`, `SAS`) need false-positive care |
| Roles from title rules | About 95% labelled with simple, auditable rules | Misleading titles are mislabelled; ~5% stay `unclear` |
| SCD2 hash on company, title, location and description only | No false "changes" from job-board metadata noise | An edit to salary or schedule alone doesn't create a new version |
| Gold rebuilt in full every run | Always consistent with silver, simple to reason about | Cost grows with the data (negligible at this size) |
| Daily Job although fetches are every 3 days | A late fetch is picked up the next day; freshness is checked daily | Two runs in three find no new data and only rebuild gold |
| No staging environment | Simple: one branch, one prod folder | A bad push runs on the next schedule; the per-layer assertions are the guard |
| Charts drawn by hand | Nothing writes into the prod folder | Published findings can lag the data |

### Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| SerpApi key expires, quota runs out or the API changes | Fetch stops | GitHub emails on a failed workflow; `run_log` fails the Job once the newest fetch is more than 5 days old |
| GitHub disables the scheduled workflow (it does this for repos with no activity for 60 days) | Fetch stops silently | Same 5-day freshness check; re-enable from the Actions tab |
| The API response shape changes | Silver parses fields as null | Auto Loader routes unexpected fields to `_rescued_data`, and a bronze assertion fails the Job; raw files are kept for replay |
| The Free Edition workspace is deleted | Lakehouse lost | Rebuild from git: raw data, notebooks and config are all versioned, and the Job setup is documented below |
| `htidocid` collision (about 1 in 300 IDs) | Two jobs merged into one posting | Documented in the silver notes; small effect on counts |
| A bad commit to `main` | The next scheduled run fails or writes wrong data | Assertions in every layer stop the run; failure email; gold is rebuilt from silver on the next good run |

---

## Design decisions, and how they changed

The final design is the result of several course corrections. Each one came from inspecting the real data rather than from assumptions.

### 1. Stack: from many tools to a Databricks-centred lakehouse

**Initial plan:** a scraper → DuckDB or Postgres → dbt for transforms → Dagster for orchestration.

**Changed to:** Databricks as the single platform. Delta Lake is the storage layer, Spark handles the transforms, and a Databricks Job handles scheduling.

**Why:** one platform covers storage (Delta Lake), compute (Spark), governance (Unity Catalog) and scheduling (Jobs), so there are fewer moving parts and no glue code between tools. Spark and Databricks also appear in about a third of Malaysian data engineer ads (see [findings](#data-engineer-deep-dive)). Postgres, DuckDB, dbt and Dagster were dropped.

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

Silver merges **one fetch date at a time, oldest first**, and only dates newer than what it already holds; with nothing new it exits early. Re-running it changes nothing. In-batch duplicates (the same posting found by several search terms) are resolved with a deterministic tie-break, so a re-run always picks the same row.

### 7. About a third of descriptions are summaries

Tool statistics looked low, and 64 postings matched no tool at all, including plain "Data Engineer" titles. The cause: aggregator boards (JobLeads, Trabajo.org, Jooble, Hiredly) give Google about 500-character rewritten summaries without the requirements list. Description length splits cleanly: 124 postings under 600 characters, 2 between 600 and 799, 253 at 800 or more.

**Fix:** a `has_full_description` flag (≥ 800 characters). Tool percentages use only full-description jobs as the denominator; role counts still use every posting, since a summary has a usable title.

### 8. Reposts: count jobs, not listings

The same job is often listed several times: by recruitment agencies, on several boards, or in several cities (one employer listed one job in five cities). In gold, a `job_key` (normalised company + title) merges these. Today **587 kept listings → 515 jobs (about 12% reposts)**, and every aggregate counts distinct jobs.

### 9. Roles: title rules first, description scoring deferred

The plan was to label roles from the job *description* rather than the title, since titles can mislead. Exploring the titles first showed that ordered title rules (first match wins, most specific first) already label **about 95%** of postings, and that the cases they get wrong are clear: semiconductor test or process roles, trainers and academics (excluded as `non_data`). Description-based scoring for the remaining `unclear` titles is [on hold](#on-hold).

### 10. Rules as configuration, not code

The tool vocabulary (82 tools: category, regex, parent ecosystem), the role and seniority rules, and the source filters live in YAML under `config/`. Every regex was spot-checked against real text before it was added (e.g. `Excel` excludes "**to excel** and serve", and `Oracle Database` excludes Oracle's business apps). A tool vocabulary was chosen over an LLM for transparency and repeatability. Watching for false positives (`R`, `SAS`, "spark", "excel") is part of the process.

### 11. Findings as charts in the repo, not a Databricks dashboard

**Initial plan:** a Databricks AI/BI dashboard for the findings and another for pipeline health.

**Changed to:** `gold/findings_charts` draws the findings with matplotlib and saves them as PNGs in `docs/charts/`, which this README shows.

**Why:** on Free Edition a dashboard can only be opened by someone logged in to the workspace, so a visitor to this repo would see nothing. A PNG in the repo is visible to anyone and versioned with the code. The notebook is run by hand from the dev Git folder: writing files into the prod folder would leave it with local changes and block the Job's automatic pull.

### 12. Junior-friendly: reading the level beyond the title

About 60% of data engineer titles don't state a level, so title-based seniority alone can't answer "how many jobs are open to juniors?". For titles with no level, the description is read for the **minimum years of experience** asked (the lowest number in phrases like "3–5 years of experience"); about 45% of descriptions state one. A job is **junior-friendly** if its title says intern or junior, or its title has no level and it asks for 2 years or less. Salaries are parsed the same way: converted to RM per month, a range becomes its midpoint, and non-RM or hourly pay is skipped.

---

## Data quality summary

| Issue | Size | Handling |
|---|---|---|
| Unstable `job_id` | Every row | Decode and use `htidocid` |
| Job-board metadata noise | 4 of 5 early "changes" | Narrower hash, sticky salary/schedule |
| Aggregator summaries | ~31% of jobs | `has_full_description`; tool % denominator = full descriptions |
| Reposts | ~12% of kept listings | `job_key`; aggregates count distinct jobs |
| Spam sources and non-data titles | 22 of 609 postings | `config/source_filters.yaml` and the `non_data` title rule |
| Salary shown | ~22% of raw listings | Parsed only in `findings_charts`; findings show `n` next to every pay figure |
| Non-Malaysian job with a Malaysian location | ≥1 | Not filterable cheaply; documented (US$ salaries are skipped) |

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

### 4. Tests (local)

```powershell
pip install -r requirements-dev.txt
pytest -v
```

`tests/test_config.py` checks the files in `config/` (every regex compiles, is lower-case and can't match empty text; tool names are unique; categories are valid) and that the fetch schedule × calls per run stays within SerpApi's 250 searches a month. No Spark or network needed.

### 5. Findings charts (by hand)

1. In the **dev** Git folder (never prod), Pull, then open `gold/findings_charts` and **Run all**.
2. Commit and push the changed PNGs in `docs/charts/` from the Git dialog.
3. Update the numbers in [Findings](#findings) from the charts and the notebook's printed tables.

---

## Known limitations

- **Hiring demand, not usage.** The numbers reflect what job ads ask for.
- **Coverage.** Limited to Google Jobs results for the configured search terms, from late November 2026.
- **Summaries.** About a third of jobs can't contribute to tool statistics.
- **Rule-based labels.** Role labels are not yet checked against a hand-labelled sample.
- **Levels and pay are heuristics.** Years of experience and salaries are read from text with regexes. Only about a third of data engineer ads show a salary, and no entry-level one does yet.
- **Trends.** The window is two weeks. The rising/falling test treats every job as independent, so a few employers posting many similar ads can look like a market shift; one extra fetch was enough to overturn most of the earlier "significant" changes.
- **Deduplication.** Some title variants of the same job are not merged.

---

## Roadmap

### Next

- Let the Job keep collecting; refresh the charts and [Findings](#findings) by hand every few weeks.

### On hold

| Item | Why it's on hold | What would restart it |
|---|---|---|
| Pipeline-health dashboard on `pipeline_runs` (queries ready in `ops/pipeline_health_dashboard.sql`) | Focus moved to the findings; failure emails and the run log's freshness check already cover alerting | A few weeks of `pipeline_runs` history worth plotting |
| Monthly trend charts (`agg_tools_by_month`) | Needs at least 3 months of data to mean anything | Around March 2027 |
| Company-aware trend test | The current test counts jobs, so one employer's batch of similar ads can look significant | Before relying on the rising/falling skills chart |
| Salary and years-of-experience parsing in gold | Currently computed only inside `findings_charts` | When another notebook or a dashboard needs pay or levels |
| Description-based role scoring for `unclear` titles | Only 26 jobs (5%) are `unclear` | If the `unclear` share grows |
| Hand-labelled evaluation of the role rules | Time | Before making stronger role-level claims |
| Automating `findings_charts` | Writing PNGs from the Job would edit the prod folder | A route that doesn't touch prod (e.g. write to a Volume, commit from GitHub Actions) |
| Fetching on days 29–31 | 10 runs × 24 calls fits the 250-search free tier | A bigger SerpApi quota |
| A chatbot over the findings | Nice-to-have | After the above |
