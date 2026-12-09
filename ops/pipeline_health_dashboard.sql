-- Pipeline-health dashboard (Databricks AI/BI): the three datasets behind it.
-- Paste each query into the dashboard's Data tab as its own dataset, named as below.
-- Times are shown in Malaysia time (MYT); the tables store UTC.


-- Dataset: health
-- One row: how fresh the data is right now, and the newest run's counts.
-- Ages are computed live, so a Job that has stopped running shows up here too
-- (run_log's own check can only fire when the Job runs).
SELECT
  date_format(from_utc_timestamp(run_at, 'Asia/Kuala_Lumpur'), 'yyyy-MM-dd HH:mm') AS last_run_myt,
  round((unix_timestamp(current_timestamp()) - unix_timestamp(run_at)) / 3600, 1)  AS hours_since_last_run,
  latest_fetch_date,
  datediff(to_date(from_utc_timestamp(current_timestamp(), 'Asia/Kuala_Lumpur')),
           latest_fetch_date)                                                     AS days_since_fetch,
  CASE
    WHEN datediff(to_date(from_utc_timestamp(current_timestamp(), 'Asia/Kuala_Lumpur')), latest_fetch_date) <= 4 THEN 'On time'
    WHEN datediff(to_date(from_utc_timestamp(current_timestamp(), 'Asia/Kuala_Lumpur')), latest_fetch_date) <= 5 THEN 'Late'
    ELSE 'Stale: check the GitHub fetch'
  END                                                                             AS fetch_status,
  silver_postings,
  active_postings,
  kept_postings,
  gold_jobs
FROM workspace.jobs.pipeline_runs
ORDER BY run_at DESC
LIMIT 1;


-- Dataset: per_fetch
-- One row per fetch date, rebuilt from bronze and silver, so it covers every fetch since
-- 25 Nov 2026 (the run log only starts when run_log was added).
--   raw_listings      jobs in the API responses (before deduplication)
--   new_postings      postings seen for the first time in that fetch
--   changed_postings  postings seen before whose content changed (a new SCD2 version)
--   postings_to_date  running total of distinct postings
WITH files AS (
  SELECT
    to_date(element_at(split(source_file, '/'), -2)) AS fetch_date,   -- .../raw/<date>/<file>.json
    count(*)                                         AS files,
    sum(json_array_length(jobs_results))             AS raw_listings
  FROM workspace.jobs.bronze_raw
  GROUP BY 1
),
versions AS (
  SELECT
    valid_from                            AS fetch_date,
    count_if(valid_from = first_seen)     AS new_postings,
    count_if(valid_from > first_seen)     AS changed_postings
  FROM workspace.jobs.silver_postings
  GROUP BY 1
)
SELECT
  f.fetch_date,
  f.files,
  f.raw_listings,
  coalesce(v.new_postings, 0)                                       AS new_postings,
  coalesce(v.changed_postings, 0)                                   AS changed_postings,
  sum(coalesce(v.new_postings, 0)) OVER (ORDER BY f.fetch_date)     AS postings_to_date
FROM files f
LEFT JOIN versions v USING (fetch_date)
ORDER BY f.fetch_date;


-- Dataset: run_history
-- The last 30 logged runs, newest first. job_run_id is "manual" for runs started by hand.
SELECT
  date_format(from_utc_timestamp(run_at, 'Asia/Kuala_Lumpur'), 'yyyy-MM-dd HH:mm') AS run_at_myt,
  job_run_id,
  latest_fetch_date,
  fetch_age_days,
  bronze_files,
  silver_postings,
  new_postings,
  changed_postings,
  gold_jobs
FROM workspace.jobs.pipeline_runs
ORDER BY run_at DESC
LIMIT 30;
