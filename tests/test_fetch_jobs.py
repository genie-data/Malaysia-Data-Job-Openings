"""
Tests for ingestion/fetch_jobs.py: why each search term stops, the fetch log, and the exit code.

No real API calls: call_api is replaced by a fake that plays back scripted responses,
time.sleep is replaced so the tests don't wait, and every file goes to pytest's tmp_path.
"""

import json

import pytest
import requests

from ingestion import fetch_jobs

FAKE_KEY = "FAKE-KEY-123"
NO_MORE = {"error": "Google hasn't returned any results for this query."}


# --- Fakes -------------------------------------------------------------------

class FakeResponse:
    """Just enough of requests.Response for fetch_jobs: .ok, .status_code, .text, .json()."""

    def __init__(self, body, status=200):
        self.body = body
        self.status_code = status
        self.ok = status < 400
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        if isinstance(self.body, str):
            return json.loads(self.body)        # invalid JSON raises ValueError, like requests
        return self.body


def page(more=True):
    """A normal results page; more=False means there is no next_page_token."""
    body = {"jobs_results": [{"title": "Data Engineer"}]}
    if more:
        body["serpapi_pagination"] = {"next_page_token": "next"}
    return FakeResponse(body)


@pytest.fixture
def api(monkeypatch):
    """Replace call_api and time.sleep. Tests fill api.script[term] with one item per call:
    a FakeResponse to return, or an exception to raise."""

    class FakeApi:
        script = {}
        calls = []
        sleeps = 0

    def fake_call_api(api_key, term, next_page_token=None):
        FakeApi.calls.append((term, next_page_token))
        item = FakeApi.script[term].pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def fake_sleep(seconds):
        FakeApi.sleeps += 1

    monkeypatch.setattr(fetch_jobs, "call_api", fake_call_api)
    monkeypatch.setattr(fetch_jobs.time, "sleep", fake_sleep)
    return FakeApi


def fetch_one(api, tmp_path, responses):
    """Fetch a single term ('data engineer') whose calls return `responses`, in order."""
    api.script["data engineer"] = responses
    pages_saved, stop_reason, detail, calls = fetch_jobs.fetch_term(
        FAKE_KEY, "data engineer", tmp_path / "raw", calls_made=0)
    return pages_saved, stop_reason, detail


# --- One test per stop_reason --------------------------------------------------

def test_max_pages_when_all_four_pages_are_saved(api, tmp_path):
    pages_saved, stop_reason, _ = fetch_one(api, tmp_path, [page(), page(), page(), page()])
    assert (pages_saved, stop_reason) == (4, "max_pages")
    assert len(list((tmp_path / "raw").glob("*.json"))) == 4
    assert api.sleeps == 3                      # a pause before every call except the first


def test_no_more_results_when_there_is_no_next_page_token(api, tmp_path):
    pages_saved, stop_reason, _ = fetch_one(api, tmp_path, [page(), page(more=False)])
    assert (pages_saved, stop_reason) == (2, "no_more_results")


def test_no_more_results_when_google_runs_out_after_page_1(api, tmp_path):
    pages_saved, stop_reason, _ = fetch_one(api, tmp_path, [page(), FakeResponse(NO_MORE)])
    assert (pages_saved, stop_reason) == (1, "no_more_results")


def test_google_no_results_on_page_1_is_an_error(api, tmp_path):
    # Nothing at all for a term usually means a bad query or a broken search.
    pages_saved, stop_reason, detail = fetch_one(api, tmp_path, [FakeResponse(NO_MORE)])
    assert (pages_saved, stop_reason) == (0, "error")
    assert "hasn't returned any results" in detail


@pytest.mark.parametrize("bad_response", [
    FakeResponse({"error": "Invalid API key."}, status=401),
    FakeResponse({"error": "Your account has run out of searches."}),   # API error with HTTP 200
    FakeResponse({}, status=500),                                        # HTTP error, no message
], ids=["invalid-key-401", "out-of-searches-200", "server-error-500"])
@pytest.mark.parametrize("on_page", [1, 2])
def test_other_api_errors_are_errors_on_any_page(api, tmp_path, bad_response, on_page):
    responses = [page()] * (on_page - 1) + [bad_response]
    pages_saved, stop_reason, detail = fetch_one(api, tmp_path, responses)
    assert (pages_saved, stop_reason) == (on_page - 1, "error")
    assert detail.startswith(f"HTTP {bad_response.status_code}")


@pytest.mark.parametrize("failure, expected_detail", [
    (requests.ConnectionError("https://serpapi.com/search?api_key=" + FAKE_KEY), "ConnectionError"),
    (requests.Timeout("timed out"), "Timeout"),
    (FakeResponse("<html>not json</html>"), "JSONDecodeError"),
    (FakeResponse("[1, 2, 3]"), "ValueError"),                           # JSON, but not an object
], ids=["connection-error", "timeout", "invalid-json", "json-not-an-object"])
def test_request_exceptions_and_invalid_json_are_errors(api, tmp_path, failure, expected_detail):
    pages_saved, stop_reason, detail = fetch_one(api, tmp_path, [page(), failure])
    assert (pages_saved, stop_reason, detail) == (1, "error", expected_detail)


def test_call_cap_stops_the_run_and_every_term_still_appears(api, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_jobs, "MAX_CALLS_PER_RUN", 5)
    api.script = {"data engineer": [page()] * 4, "data analyst": [page()] * 4, "BI developer": []}

    results, calls = fetch_jobs.fetch_all(
        FAKE_KEY, ["data engineer", "data analyst", "BI developer"], tmp_path / "raw")

    assert calls == 5
    assert results == [
        {"term": "data engineer", "pages_saved": 4, "stop_reason": "max_pages"},
        {"term": "data analyst", "pages_saved": 1, "stop_reason": "call_cap"},
        {"term": "BI developer", "pages_saved": 0, "stop_reason": "call_cap"},   # never called
    ]


# --- The fetch log and the exit code -----------------------------------------------

@pytest.fixture
def run_main(api, tmp_path, monkeypatch):
    """Run main() with fake terms and folders under tmp_path. Returns (exit code, fetch log)."""
    monkeypatch.setattr(fetch_jobs, "load_dotenv", lambda path: None)   # never read the real .env
    monkeypatch.setenv("SERPAPI_KEY", FAKE_KEY)
    monkeypatch.setattr(fetch_jobs, "load_search_terms", lambda path: list(api.script))
    monkeypatch.setattr(fetch_jobs, "RAW_DATA_DIR", tmp_path / "raw")
    monkeypatch.setattr(fetch_jobs, "FETCH_LOG_DIR", tmp_path / "fetch_log")

    def run():
        code = fetch_jobs.main()
        [log_file] = (tmp_path / "fetch_log").glob("*.json")      # exactly one log per run
        return code, log_file.read_text(encoding="utf-8")
    return run


def test_exit_code_0_when_no_term_has_an_error(api, run_main):
    api.script = {"data engineer": [page(), page(more=False)],
                  "data analyst": [page(), FakeResponse(NO_MORE)]}
    code, log_text = run_main()

    assert code == 0
    log = json.loads(log_text)
    assert [t["stop_reason"] for t in log["terms"]] == ["no_more_results", "no_more_results"]
    assert log["calls_made"] == 4


def test_exit_code_1_when_any_term_has_an_error_and_the_log_is_still_written(api, run_main):
    api.script = {"data engineer": [requests.ConnectionError("url?api_key=" + FAKE_KEY)],
                  "data analyst": [page(more=False)]}
    code, log_text = run_main()

    assert code == 1
    log = json.loads(log_text)
    assert log["terms"] == [
        {"term": "data engineer", "pages_saved": 0, "stop_reason": "error", "detail": "ConnectionError"},
        {"term": "data analyst", "pages_saved": 1, "stop_reason": "no_more_results"},
    ]


def test_exit_code_1_without_an_api_key(api, run_main, monkeypatch):
    monkeypatch.delenv("SERPAPI_KEY")
    assert fetch_jobs.main() == 1
    assert api.calls == []                       # no call is attempted without a key


def test_api_key_never_reaches_the_log_file_or_the_console(api, run_main, caplog):
    # SerpApi doesn't echo the key, but if an error message ever did, it must be masked.
    api.script = {"data engineer": [requests.ConnectionError("url?api_key=" + FAKE_KEY)],
                  "data analyst": [FakeResponse({"error": f"Bad key {FAKE_KEY}"}, status=401)]}
    code, log_text = run_main()

    assert code == 1
    assert FAKE_KEY not in log_text
    assert FAKE_KEY not in caplog.text
    assert "***" in log_text                     # the echoed key was masked, not dropped
