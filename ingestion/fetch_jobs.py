"""
Fetch raw job postings from the SerpApi Google Jobs API.

For each search term in config/search_terms.yaml, this script requests
job results for Malaysia, follows pagination, and saves every API
response exactly as returned to:

    data/raw/YYYY-MM-DD/<term>_page_<N>.json

No parsing or cleaning happens here. That is the job of later phases.

A summary of the run (pages saved per term and why each term stopped) is
written to data/fetch_log/YYYY-MM-DD.json. The script exits with code 1 if
any term ended with an error, so the GitHub Actions run shows as failed.

Usage:
    export SERPAPI_KEY=your_key_here
    python ingestion/fetch_jobs.py
"""

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv

# --- Settings ---------------------------------------------------------------

SERPAPI_URL = "https://serpapi.com/search"
LOCATION = "Malaysia"

MAX_CALLS_PER_RUN = 25   # hard cap: free tier is 250 calls per month
MAX_PAGES_PER_TERM = 4   # 6 terms x 4 pages = 24 calls, under the cap
SLEEP_SECONDS = 2        # pause between API calls
REQUEST_TIMEOUT = 30     # seconds to wait for a response

# Paths are relative to the repo root, so the script works from any folder.
REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "search_terms.yaml"
RAW_DATA_DIR = REPO_ROOT / "data" / "raw"
FETCH_LOG_DIR = REPO_ROOT / "data" / "fetch_log"   # outside data/raw, so bronze never loads it

# SerpApi answers HTTP 200 with this error when Google has no more pages.
NO_MORE_RESULTS_TEXT = "hasn't returned any results"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger(__name__)


# --- Helpers ----------------------------------------------------------------

def load_search_terms(path):
    """Read the list of search terms from the YAML config file."""
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    return config["search_terms"]


def slugify(term):
    """Turn 'BI developer' into 'bi_developer' for use in file names."""
    return term.strip().lower().replace(" ", "_")


def save_raw_response(raw_text, output_dir, term, page):
    """Write the response body to disk exactly as received."""
    output_dir.mkdir(parents=True, exist_ok=True)
    file_path = output_dir / f"{slugify(term)}_page_{page}.json"
    file_path.write_text(raw_text, encoding="utf-8")
    log.info("Saved %s/%s", output_dir.name, file_path.name)


def call_api(api_key, term, next_page_token=None):
    """Make one request to SerpApi. Returns the HTTP response."""
    params = {
        "engine": "google_jobs",
        "q": term,
        "location": LOCATION,
        "gl": "my",   # Google country: Malaysia
        "hl": "en",   # interface language: English
        "api_key": api_key,
    }
    if next_page_token:
        params["next_page_token"] = next_page_token

    return requests.get(SERPAPI_URL, params=params, timeout=REQUEST_TIMEOUT)


def fetch_term(api_key, term, output_dir, calls_made):
    """Fetch up to MAX_PAGES_PER_TERM pages for one term.

    Returns (pages_saved, stop_reason, detail, calls_made). stop_reason is one of
    "max_pages", "no_more_results", "call_cap" or "error"; detail says what went wrong.
    """
    next_page_token = None
    pages_saved = 0

    for page in range(1, MAX_PAGES_PER_TERM + 1):
        if calls_made >= MAX_CALLS_PER_RUN:
            log.warning("Reached cap of %d API calls. Stopping.", MAX_CALLS_PER_RUN)
            return pages_saved, "call_cap", None, calls_made

        # Be polite to the API: wait before every call except the first.
        if calls_made > 0:
            time.sleep(SLEEP_SECONDS)

        calls_made += 1  # count every attempt: failed calls may still use quota

        try:
            response = call_api(api_key, term, next_page_token)
            # Read the body only to check for errors and find the next page.
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("response is not a JSON object")
        except (requests.RequestException, ValueError) as e:
            # Keep only the error type: the full message contains the
            # request URL, which includes the API key.
            log.error("Request failed for '%s' page %d: %s", term, page, type(e).__name__)
            return pages_saved, "error", type(e).__name__, calls_made

        if not response.ok or "error" in data:
            error_text = str(data.get("error", "")).replace(api_key, "***")
            # Running out of pages after page 1 is normal, not a failure.
            if page > 1 and NO_MORE_RESULTS_TEXT in error_text:
                return pages_saved, "no_more_results", None, calls_made
            log.error("API error for '%s' page %d (HTTP %d): %s",
                      term, page, response.status_code, error_text)
            return pages_saved, "error", f"HTTP {response.status_code}: {error_text}", calls_made

        save_raw_response(response.text, output_dir, term, page)
        pages_saved += 1

        next_page_token = data.get("serpapi_pagination", {}).get("next_page_token")
        if not next_page_token:
            return pages_saved, "no_more_results", None, calls_made

    return pages_saved, "max_pages", None, calls_made


def fetch_all(api_key, terms, output_dir):
    """Fetch every term. Returns (one result per term, calls_made).
    Every term gets a result, even one that saved 0 pages."""
    results = []
    calls_made = 0
    for term in terms:
        log.info("Searching: '%s'", term)
        pages_saved, stop_reason, detail, calls_made = fetch_term(api_key, term, output_dir, calls_made)
        result = {"term": term, "pages_saved": pages_saved, "stop_reason": stop_reason}
        if detail:
            result["detail"] = detail
        results.append(result)
    return results, calls_made


def write_fetch_log(results, run_date, calls_made, log_dir):
    """Save the run summary to <log_dir>/<run_date>.json. No API key or request URL in it."""
    log_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "run_date": run_date,
        "calls_made": calls_made,
        "max_calls": MAX_CALLS_PER_RUN,
        "terms": results,
    }
    path = log_dir / f"{run_date}.json"
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log.info("Fetch log written: %s/%s", log_dir.name, path.name)
    return path


# --- Main -------------------------------------------------------------------

def main():
    """Fetch every term, write the fetch log, and return the exit code:
    1 if any term ended with an error, otherwise 0."""
    # Load SERPAPI_KEY from a local .env file if one exists. In GitHub
    # Actions there is no .env, so the key comes from the repo secret.
    load_dotenv(REPO_ROOT / ".env")
    api_key = os.environ.get("SERPAPI_KEY")
    if not api_key:
        log.error("SERPAPI_KEY environment variable is not set.")
        return 1

    terms = load_search_terms(CONFIG_PATH)
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    results, calls_made = fetch_all(api_key, terms, RAW_DATA_DIR / run_date)
    write_fetch_log(results, run_date, calls_made, FETCH_LOG_DIR)

    log.info("Done. API calls used this run: %d/%d", calls_made, MAX_CALLS_PER_RUN)
    failed_terms = [r["term"] for r in results if r["stop_reason"] == "error"]
    if failed_terms:
        log.error("Terms with errors: %s", ", ".join(failed_terms))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
