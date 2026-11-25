"""
Fetch raw job postings from the SerpApi Google Jobs API.

For each search term in config/search_terms.yaml, this script requests
job results for Malaysia, follows pagination, and saves every API
response exactly as returned to:

    data/raw/YYYY-MM-DD/<term>_page_<N>.json

No parsing or cleaning happens here. That is the job of later phases.

Usage:
    export SERPAPI_KEY=your_key_here
    python ingestion/fetch_jobs.py
"""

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
    log.info("Saved %s", file_path.relative_to(REPO_ROOT))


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


# --- Main -------------------------------------------------------------------

def main():
    # Load SERPAPI_KEY from a local .env file if one exists. In GitHub
    # Actions there is no .env, so the key comes from the repo secret.
    load_dotenv(REPO_ROOT / ".env")
    api_key = os.environ.get("SERPAPI_KEY")
    if not api_key:
        log.error("SERPAPI_KEY environment variable is not set.")
        sys.exit(1)

    terms = load_search_terms(CONFIG_PATH)
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    output_dir = RAW_DATA_DIR / run_date

    calls_made = 0
    failed_terms = []

    for term in terms:
        log.info("Searching: '%s'", term)
        next_page_token = None

        for page in range(1, MAX_PAGES_PER_TERM + 1):
            if calls_made >= MAX_CALLS_PER_RUN:
                log.warning("Reached cap of %d API calls. Stopping.", MAX_CALLS_PER_RUN)
                break

            # Be polite to the API: wait before every call except the first.
            if calls_made > 0:
                time.sleep(SLEEP_SECONDS)

            calls_made += 1  # count every attempt: failed calls may still use quota

            try:
                response = call_api(api_key, term, next_page_token)
                # Read the body only to check for errors and find the next page.
                data = response.json()
            except (requests.RequestException, ValueError) as e:
                # Log only the error type: the full message contains the
                # request URL, which includes the API key.
                log.error("Request failed for '%s' page %d: %s", term, page, type(e).__name__)
                failed_terms.append(term)
                break  # skip the rest of this term, move to the next one

            if not response.ok or "error" in data:
                # e.g. invalid key, or "Google hasn't returned any results".
                # Running out of results on a later page is normal, not a failure.
                log.warning("API error for '%s' page %d (HTTP %d): %s",
                            term, page, response.status_code, data.get("error"))
                if page == 1:
                    failed_terms.append(term)
                break

            save_raw_response(response.text, output_dir, term, page)

            next_page_token = data.get("serpapi_pagination", {}).get("next_page_token")
            if not next_page_token:
                break  # no more pages

    log.info("Done. API calls used this run: %d/%d", calls_made, MAX_CALLS_PER_RUN)
    if failed_terms:
        log.warning("Terms with errors: %s", ", ".join(failed_terms))


if __name__ == "__main__":
    main()
