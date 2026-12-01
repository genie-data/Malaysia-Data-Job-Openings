# Malaysia Data Jobs ELT

An ELT pipeline that collects Malaysian data job postings to find out which
data platforms and cloud tools companies ask for.

## Phase 0: Extraction (this repo, so far)

`ingestion/fetch_jobs.py` calls the [SerpApi Google Jobs API](https://serpapi.com/google-jobs-api)
for each term in `config/search_terms.yaml` (location: Malaysia), follows
pagination, and saves each response **unchanged** to:

```
data/raw/YYYY-MM-DD/<term>_page_<N>.json
```

A GitHub Actions workflow (`.github/workflows/fetch.yml`) runs it every 3 days
at 09:00 Malaysia time and commits the new files back to the repo.

Later phases load these files into Databricks as bronze/silver/gold Delta tables.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Put your key in .env (gitignored):  SERPAPI_KEY=your_key
python ingestion/fetch_jobs.py
```

## Set up GitHub Actions

1. Push this repo to GitHub.
2. Go to **Settings → Secrets and variables → Actions** and add a secret
   named `SERPAPI_KEY`.
3. Trigger a first run from the **Actions** tab ("Run workflow").

## API budget

The SerpApi free tier allows 250 searches per month. Each run is capped at
25 calls (6 terms × up to 4 pages = 24). The workflow runs on days
1, 4, 7 … 28 of each month (10 runs), so a month uses at most 240 calls.
