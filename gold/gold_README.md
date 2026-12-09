# Gold layer

Gold turns the silver posting history (`workspace.jobs.silver_postings`) into analysis-ready tables: which roles Malaysian companies hire for, at what level, and which tools, platforms and cloud ecosystems they ask for.

Gold is fully derived from silver and rebuilt on every run (`mode("overwrite")`). It holds no state of its own, so any rule change is applied by simply re-running it.

## Notebooks (run in this order)

| Notebook | Builds |
|---|---|
| `gold_postings` | `dim_posting`: one row per posting, with role family, seniority, quality flags and lifecycle dates |
| `gold_tools` | `dim_tool` (from `config/tools.yaml`) and `posting_tools` (which tools each posting mentions) |
| `gold_aggregates` | The `agg_*` tables the dashboard reads, then assertions that fail the run if gold doesn't match silver |

Run by hand, not part of the Job: `gold_checks` (dim_posting and tool-coverage checks, data-quality exploration) `Exploration_titles` (how the title and tool rules were drafted), and `findings_charts` (draws the findings as PNGs into `docs/charts/` for the README, plus a data engineer deep dive: junior-friendliness, pay by seniority, core stack, rising/falling skills, locations; run it from the dev Git folder, not prod).

## Configuration (`config/`)

All rules live in YAML, so they can be changed without touching code.

| File | Contents |
|---|---|
| `tools.yaml` | 82 tools in 9 categories (cloud, data_platform, processing, database, bi, language, ml_ai, spreadsheet_lowcode, devops_tooling), each with a regex `pattern` and a `parent` ecosystem |
| `role_rules.yaml` | Ordered title rules (first match wins) for role family, and seniority rules |
| `source_filters.yaml` | Spam job-board sources, and the minimum description length treated as a "full" description |

## Tables

| Table | Grain | Purpose |
|---|---|---|
| `dim_posting` | one row per posting (`htidocid`) | Role family, seniority, `job_key`, quality flags, `first_seen` / `last_seen` / `is_active` |
| `dim_tool` | one row per tool | Category and parent ecosystem |
| `posting_tools` | posting × tool | Bridge table: which tools a posting mentions, and where (`title` / `description` / `both`) |
| `agg_roles` | role family × seniority | Jobs all time and currently open |
| `agg_tools` | tool | Share of jobs mentioning each tool; rank overall and within category |
| `agg_tools_by_role` | role family × tool | The same, per role; rank within role and within role + category |
| `agg_ecosystem` | role family (or `all`) × parent | Share of jobs touching each ecosystem (Microsoft, Azure, AWS, GCP, Apache …) |
| `agg_tools_by_month` | month × tool | Share of each month's new jobs mentioning each tool (month = first time the job was seen) |

In every `agg_*` table, **`postings` means distinct jobs (`job_key`)**, and **`base_postings`** is the denominator behind each percentage, stored so charts can show "n = …".

## Design decisions

### Role family from the job title
Titles are matched against ordered regex rules; the first match wins. Order matters, e.g. `data_scientist` is checked before `data_analyst` ("Analyst, Risk Data Scientist"), and `analytics_engineer` before `data_engineer`. A broad Power BI / dashboard rule comes *after* `data_analyst`, so "Data Analyst: Power BI, SQL" stays an analyst.

- Title rules label about 95% of kept postings. The rest are `unclear` (mostly "Software Engineer (Data Analytics)" style titles).
- A `non_data` rule removes roles that only look like data jobs: semiconductor test, quality and process engineering, facilities, trainers, academics.
- `role_method` records how each label was decided (`title` or `none`), ready for description-based scoring to be added later.

### Seniority from the job title
`intern`, `junior`, `senior`, otherwise **`unspecified`**, not "mid", because most titles simply don't state a level and guessing one would distort the numbers.

### Tool matching
Each tool's regex is run against the lower-cased title and description (`crossJoin` of postings × tools, with the small tool table broadcast to every worker). Patterns were checked against real text before being added. For example:
- `Excel` excludes the verb ("our vision is **to excel**", "you will **excel in**").
- `Oracle Database` excludes Oracle's business applications (Agile PLM, Fusion, EBS, NetSuite).
- `R` was spot-checked and its matches are genuine ("Python or R").

### Data quality

**1. Aggregator summaries (about one third of postings).** JobLeads, Trabajo.org, Jooble and Hiredly supply Google with ~500-character rewritten summaries that usually drop the requirements list. Description length splits cleanly: 124 postings under 600 characters, 2 between 600 and 799, 253 at 800 or more.
- `has_full_description` = description ≥ 800 characters.
- **Tool percentages use only full-description jobs as the denominator.** Using all postings would understate every tool by roughly a third.
- Role counts use all kept postings, since a summary still has a usable title.

**2. Reposts (about 6% of listings).** The same job is often listed several times: by recruitment agencies, on several boards, or in several cities. One employer listed one job in five cities.
- `job_key` = hash of normalised company + title (lower-cased, punctuation collapsed). Location is deliberately left out, because the same job is often listed under different cities.
- All aggregates count **distinct jobs** (`job_key`), not listings: 363 kept listings → 340 jobs.

**3. Spam sources.** A few listings come from South African template sites and a recruiter post with no content. They are excluded through `config/source_filters.yaml` (`exclude_reason = spam_source`).

`dim_posting.exclude_reason` records why a posting was excluded (`spam_source`, `non_data`); NULL means it is kept. All aggregates use kept postings only.

## Early findings (3 batches, 25 Nov – 1 Dec 2026)

Based on 340 jobs, of which 229 have full descriptions. Early numbers that will move as data accumulates.

- **SQL (68%) and Python (59%)** are the baseline for almost every data role.
- **The market is Microsoft-centred.** Microsoft tools appear in about half of all jobs and in about three quarters of data analyst jobs. Power BI (37%) is well ahead of Tableau (21%), and Azure (22%) is ahead of AWS (15%) and GCP (10%).
- **Databricks (15%) leads the data platforms,** ahead of Snowflake (10%). Microsoft Fabric is already level with BigQuery (7%).
- **Spark (21%) dominates processing.** Azure Data Factory, Kafka, Airflow and dbt sit around 7–8% each.
- **GenAI is the top ML skill:** LLM/GenAI appears in 14% of all jobs and about 40% of data scientist jobs, ahead of scikit-learn and TensorFlow.
- **Roles look different from each other.** Data analysts: Power BI, Excel, SQL. Data engineers: SQL, Python, Azure, Spark, AWS. Data scientists: Python, SQL, GenAI, scikit-learn.
- **"Analytics engineer" titles look like data engineering.** They mention Spark and Databricks *more* often than data engineer titles do, and dbt is not in their top 5.
- **Entry-level roles are scarce.** Where seniority is stated, senior titles outnumber intern/junior roughly 4 to 1, and only about 6% of data engineer jobs are labelled intern or junior.

## Known limitations

- **Hiring demand, not usage.** These numbers measure what companies *ask for* in job ads, not what they actually run.
- **Source coverage.** Only what Google Jobs returns for the configured search terms (via SerpApi), and only from about 25 Nov 2026.
- **Summaries.** About a third of postings can't contribute to tool statistics.
- **Rule-based labels.** Role families come from title rules and haven't yet been checked against a hand-labelled sample.
- **Deduplication.** `job_key` doesn't merge title variants such as "BI Developer" vs "BI Developer (Manufacturing Supply Chain)".
- **Location.** At least one non-Malaysian job was listed with a Malaysian location and couldn't be filtered.
- **Trends.** Monthly trends need at least 3–6 months of data before they mean anything.

## Planned

- Description-based role scoring for `unclear` titles: tool signal weights plus responsibility phrases.
- Hand-label about 50 postings (oversampling analytics engineers) and report how often the title rules agree.
