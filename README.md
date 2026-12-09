# Malaysia Data Jobs ELT

An ELT pipeline that collects Malaysian data job postings over time to answer one question:

> **Which data platforms, cloud services and tools are Malaysian companies hiring for, and how does that differ by role and seniority?**

It covers all data roles (data engineer, analyst, scientist, analytics engineer, BI developer, ML engineer), not just one, and keeps the history of every posting so trends can be measured as data accumulates. A [data engineer deep dive](#data-engineer-deep-dive) looks at junior openings, pay, the core stack and which skills are rising or falling.

The point of the project is twofold: produce an honest picture of the Malaysian data job market, and get hands-on with a real Databricks lakehouse (Spark, Delta Lake, Unity Catalog, Auto Loader, MERGE, Jobs).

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

Data so far: 5 fetches (25 Nov – 7 Dec 2026), **895 raw listings → 543 distinct postings → 522 kept (spam and non-data titles removed) → 465 distinct jobs** (reposts merged), of which 320 have a full description.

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
  gold     dim_posting, dim_tool, posting_tools, agg_*   labels, quality flags, aggregate tables
  ops      pipeline_runs       one row per Job run: layer sizes, latest fetch date, freshness

Databricks Job malaysia-data-jobs-pipeline (daily, 11:00 MYT, from a prod Git folder of main)
  sync_raw → bronze → silver ─┬→ gold_postings ─┐
                              └→ gold_tools ────┴→ gold_aggregates → run_log

By hand, from the dev Git folder
  gold/findings_charts → docs/charts/*.png → shown in this README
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
                              pipeline_health_dashboard.sql (dashboard queries, on hold)

*_checks notebooks, Exploration_titles and findings_charts are run by hand; they are not part of the Job.
```

Layer-specific design notes: [`bronze/bronze_README.md`](bronze/bronze_README.md) · [`silver/silver_README.md`](silver/silver_README.md) · [`gold/gold_README.md`](gold/gold_README.md)

---

## Findings

Based on 465 distinct jobs from 5 fetches (25 Nov – 7 Dec 2026), 320 of them with a full description. Tool percentages are shares of **jobs with a full description** that mention the tool (summaries are too short to list tools; see [design decision 7](#7-about-a-third-of-descriptions-are-summaries)).

**Framing:** these numbers measure what companies **ask for in job ads**, not what they actually use, and only what Google Jobs returns for the configured search terms. Two weeks of data is a snapshot, not a trend.

### All data roles

- **Data engineer is the most advertised role** (147 jobs), ahead of data analyst (99), data scientist (93), analytics engineer (50) and BI developer (42).
- **SQL (68%) and Python (58%)** are the baseline for every data role.
- **The market is Microsoft-centred:** Microsoft tools appear in half of all jobs. Power BI (37%) is well ahead of Tableau (20%), and Azure (23%) is ahead of AWS (16%) and GCP (11%).
- **Each role has a clear profile:** data analysts are asked for Power BI (58%) and Excel (53%); data scientists for Python (85%) and GenAI (36%); analytics engineers for SQL (82%), Spark (42%) and Databricks (33%); BI developers for SQL (86%), Power BI (61%) and Tableau (54%).
- **"Analytics engineer" titles look like data engineering:** they mention Spark (42%) and Databricks (33%) at least as often as data engineer titles do (35% and 32%).
- **Entry-level titles are scarce:** where a title states a level, senior titles outnumber intern/junior roughly 4 to 1.
- **Recruitment agencies post a lot:** Michael Page, Hays, Randstad and Robert Walters are among the 15 biggest posters, next to Mastercard, Luxoft, EY, Grab and Shopee.

![Most-requested tools](docs/charts/top_tools.png)
![Jobs by role and seniority](docs/charts/roles_seniority.png)
![Which roles ask for which tools](docs/charts/tools_by_role.png)
![Vendor and cloud ecosystems](docs/charts/ecosystems.png)
![Who posts the most data jobs](docs/charts/companies.png)

### Data engineer deep dive

147 distinct data engineer jobs, 96 with a full description.

- **Only 12% are open to juniors** (17 of 147): 9 have an intern or junior title, and 8 have no level in the title but ask for 2 years of experience or less. A third have a senior or lead title, and another 27% have no level in the title but ask for 3+ years. See [design decision 12](#12-junior-friendly-reading-the-level-beyond-the-title) for how this is measured.
- **Pay:** 48 of 147 ads show a salary, and none of them is an intern or junior role, so entry-level pay can't be measured yet. Senior titles have a median of **RM 11.8k a month** (12 ads); jobs with no level in the title have a median of **RM 9.3k** (36 ads). Means and ranges are printed in the notebook.
- **Core stack:** SQL (78%), Python (52%), Azure (46%), Spark (35%), Databricks (32%), CI/CD (31%) and AWS (30%). For data engineers, Azure is the main cloud, well ahead of AWS (30%) and GCP (21%).
- **Rising and falling skills (early signal only):** comparing jobs posted before 28 Nov with jobs posted from 28 Nov, Microsoft Fabric rose (+12 percentage points), and GCP, Kafka, AWS, Airflow, Synapse, BigQuery and Kubernetes fell, all passing a significance test. With 48 jobs per half and the falls moving together, this most likely reflects a few employers posting several similar ads (e.g. a GCP + Kafka stack) rather than a market shift. Fabric up and Synapse down does match Microsoft moving Synapse users to Fabric, but it is too early to call.
- **Location:** almost half are in Kuala Lumpur (70), then Petaling Jaya (19); only 3% are marked work-from-home.

![Data engineer jobs open to juniors](docs/charts/de_junior_friendly.png)
![Data engineer pay by seniority](docs/charts/de_pay.png)
![The data engineer stack](docs/charts/de_core_stack.png)
![Rising and falling data engineer skills](docs/charts/de_skill_trends.png)
![Where the data engineer jobs are](docs/charts/de_locations.png)

---

## Constraints

The design is shaped by these limits:

| Constraint | Effect on the design |
|---|---|
| **SerpApi free tier: 250 searches/month** | Hard cap of 25 API calls per run; runs every 3 days on days 1–28 (10 runs/month) |
| **Databricks Free Edition** | Restricted outbound internet, so the fetch runs *outside* Databricks. Inactive accounts may be deleted, so raw data is also kept in git. Dashboards need a workspace login, so findings are published as PNG charts |
| **Serverless compute only** | No cluster tuning; ANSI SQL mode is on (casting `""` to int raises an error rather than returning null, so code guards against it) |
| **Under 5 hours a week** | Fewer tools, small phases, deferred "nice to have" work (see [On hold](#on-hold)) |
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

Silver merges **one fetch date at a time, oldest first**, and only dates newer than what it already holds; with nothing new it exits early. Re-running it changes nothing. In-batch duplicates (the same posting found by several search terms) are resolved with a deterministic tie-break, so a re-run always picks the same row.

### 7. About a third of descriptions are summaries

Tool statistics looked low, and 64 postings matched no tool at all, including plain "Data Engineer" titles. The cause: aggregator boards (JobLeads, Trabajo.org, Jooble, Hiredly) give Google about 500-character rewritten summaries without the requirements list. Description length splits cleanly: 124 postings under 600 characters, 2 between 600 and 799, 253 at 800 or more.

**Fix:** a `has_full_description` flag (≥ 800 characters). Tool percentages use only full-description jobs as the denominator; role counts still use every posting, since a summary has a usable title.

### 8. Reposts: count jobs, not listings

The same job is often listed several times: by recruitment agencies, on several boards, or in several cities (one employer listed one job in five cities). In gold, a `job_key` (normalised company + title) merges these. Today **522 kept listings → 465 jobs (about 11% reposts)**, and every aggregate counts distinct jobs.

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
| Reposts | ~11% of kept listings | `job_key`; aggregates count distinct jobs |
| Spam sources and non-data titles | 21 of 543 postings | `config/source_filters.yaml` and the `non_data` title rule |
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

### 4. Findings charts (by hand)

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
- **Trends.** The window is two weeks. The rising/falling test treats every job as independent, so a few employers posting many similar ads can look like a market shift.
- **Deduplication.** Some title variants of the same job are not merged.
- **No staging environment.** The Job runs whatever is on `main`; the assertions in each layer are the only guard against a bad push.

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
| Description-based role scoring for `unclear` titles | Only 23 jobs (5%) are `unclear` | If the `unclear` share grows |
| Hand-labelled evaluation of the role rules | Time | Before making stronger role-level claims |
| Automating `findings_charts` | Writing PNGs from the Job would edit the prod folder | A route that doesn't touch prod (e.g. write to a Volume, commit from GitHub Actions) |
| Fetching on days 29–31 | 10 runs × 24 calls fits the 250-search free tier | A bigger SerpApi quota |
| A chatbot over the findings | Nice-to-have | After the above |
