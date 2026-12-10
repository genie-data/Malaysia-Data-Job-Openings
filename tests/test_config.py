"""
Step 1: sanity checks on the config files in config/.

Nothing here needs Spark or the network, so the whole file runs in about a second.
The gold notebooks and the fetcher trust these files completely; a typo in a regex
or a wrong category only shows up later as odd numbers. These tests catch that at
commit time instead.

Run from the repo root:
    pytest -v

Limitation: Spark matches these patterns with Java regex, the tests compile them with
Python's `re`. The syntax used here (\\b, |, (), [], ?, +) behaves the same in both.
"""

import re
from pathlib import Path

import pytest
import yaml

from ingestion import fetch_jobs   # importable thanks to `pythonpath = .` in pytest.ini

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG = REPO_ROOT / "config"


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# Loaded once at import time, because @pytest.mark.parametrize needs the lists
# while pytest is *collecting* tests, before any test runs.
TOOLS          = load_yaml(CONFIG / "tools.yaml")
ROLE_RULES     = load_yaml(CONFIG / "role_rules.yaml")
SOURCE_FILTERS = load_yaml(CONFIG / "source_filters.yaml")
SEARCH_TERMS   = load_yaml(CONFIG / "search_terms.yaml")["search_terms"]

# The categories listed in the header of tools.yaml
CATEGORIES = {"cloud", "data_platform", "processing", "database", "bi", "language",
              "ml_ai", "spreadsheet_lowcode", "devops_tooling"}

ALL_RULES = ROLE_RULES["title_rules"] + ROLE_RULES["seniority_rules"]


def uppercase_letters(pattern):
    """Uppercase letters in a pattern, ignoring escapes such as \\b or \\d.
    Patterns are matched against lower-cased text, so an uppercase letter can never match."""
    return [c for c in re.sub(r"\\.", "", pattern) if c.isupper()]


# --- tools.yaml --------------------------------------------------------------
# parametrize runs the same test once per tool; `ids` names each run after the tool,
# so a failure reads "test_tool_pattern_compiles[Power BI]" instead of "[tool17]".

def test_tools_file_has_tools():
    assert isinstance(TOOLS, list) and len(TOOLS) > 0


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.get("name", "?"))
def test_tool_has_name_category_and_pattern(tool):
    assert {"name", "category", "pattern"} <= tool.keys()
    assert tool["category"] in CATEGORIES, f"unknown category {tool['category']!r}"


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.get("name", "?"))
def test_tool_pattern_compiles(tool):
    re.compile(tool["pattern"])          # raises re.error (and fails the test) if broken


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.get("name", "?"))
def test_tool_pattern_is_lowercase(tool):
    assert uppercase_letters(tool["pattern"]) == []


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.get("name", "?"))
def test_tool_pattern_does_not_match_empty_text(tool):
    # A pattern that matches "" (e.g. a stray trailing "|") would tag every posting.
    assert re.search(tool["pattern"], "") is None


def test_tool_names_are_unique():
    names = [t["name"] for t in TOOLS]
    duplicates = {n for n in names if names.count(n) > 1}
    assert not duplicates, f"duplicate tool names: {duplicates}"


# --- role_rules.yaml ---------------------------------------------------------

@pytest.mark.parametrize("rule", ALL_RULES, ids=lambda r: r.get("label", "?"))
def test_role_rule_pattern_compiles_and_is_lowercase(rule):
    re.compile(rule["pattern"])
    assert uppercase_letters(rule["pattern"]) == []
    assert re.search(rule["pattern"], "") is None


def test_labels_the_code_depends_on_exist():
    # gold_postings excludes postings labelled "non_data";
    # findings_charts groups seniority into exactly these three levels (+ "unspecified").
    title_labels = {r["label"] for r in ROLE_RULES["title_rules"]}
    seniority_labels = {r["label"] for r in ROLE_RULES["seniority_rules"]}
    assert "non_data" in title_labels
    assert seniority_labels == {"intern", "junior", "senior"}


# --- source_filters.yaml -----------------------------------------------------

def test_source_filters():
    for pattern in SOURCE_FILTERS["spam_sources"]:
        re.compile(pattern)
    threshold = SOURCE_FILTERS["min_full_description_length"]
    assert isinstance(threshold, int) and threshold > 0


# --- search_terms.yaml and the API budget ------------------------------------

def test_search_terms_give_unique_file_names():
    # Raw files are named <slug>_page_<N>.json; two terms with the same slug would overwrite each other.
    slugs = [fetch_jobs.slugify(t) for t in SEARCH_TERMS]
    assert len(slugs) == len(set(slugs))


def runs_per_month(cron):
    """Most runs in one month for a cron whose day-of-month field is '*', 'a-b' or 'a-b/step'.
    Example: '0 1 1-28/3 * *' -> days 1, 4, ... 28 -> 10 runs."""
    day_field = cron.split()[2]
    days, _, step = day_field.partition("/")
    first, last = (1, 31) if days == "*" else map(int, days.split("-"))
    return len(range(first, last + 1, int(step or 1)))


def test_runs_per_month_helper():
    # A test for the test helper: cheap insurance that the budget test below is right.
    assert runs_per_month("0 1 1-28/3 * *") == 10
    assert runs_per_month("0 1 */3 * *") == 11     # days 1..31: the schedule that overshot
    assert runs_per_month("0 1 * * *") == 31


def test_monthly_api_calls_fit_the_free_tier():
    workflow = load_yaml(REPO_ROOT / ".github" / "workflows" / "fetch.yml")
    # PyYAML reads the key `on:` as the boolean True (YAML 1.1), hence workflow[True].
    cron = workflow[True]["schedule"][0]["cron"]

    calls_per_run = min(len(SEARCH_TERMS) * fetch_jobs.MAX_PAGES_PER_TERM,
                        fetch_jobs.MAX_CALLS_PER_RUN)
    monthly = runs_per_month(cron) * calls_per_run
    assert monthly <= 250, f"{monthly} calls a month would exceed SerpApi's free 250"
