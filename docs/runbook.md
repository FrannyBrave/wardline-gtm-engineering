# Wardline runbook

Synthetic data only. Use this page when a daily run fails or a health check pages. Thresholds live in `data/reference/health_checks.yaml`.

## How to check the last run

What you see: the Daily runs tab, `data/processed/daily_run_summary.json`, or rows in `data/state/wardline_state.duckdb`.

Likely cause: you need the latest status, duration, row counts, and error text before you change anything.

Steps to fix:
1. Run `python3 scripts/run_health_checks.py`.
2. Open the Streamlit System health tab.
3. Read the last row in the Daily runs tab. Note the `run_id`, status, and errors.

How to confirm: the last run status is `success`, fail checks are 0, and the health report matches that `run_id`.

## A failed daily run

What you see: a Slack or local alert that says the daily run failed, with a `run_id` and a link to this section. The GitHub daily job is red. `scripts/run_daily.py` exits 1.

Likely cause: a missing day file, a quality gate miss, or a forced error in one build.

Steps to fix:
1. Copy the `run_id` from the alert.
2. Read `errors` and `error_details` for that run in the state store or the run summary.
3. If a day file is missing, restore the raw pack or rerun `python3 scripts/run_daily.py --as-of YYYY-MM-DD --dry-run`.
4. If a quality gate failed, run `python3 scripts/run_quality_gates.py` on day 0. Day 0 gates use the fixed synthetic totals. Later days use invariant checks.
5. Rerun the same as-of date. A clean rerun skips rows already processed.

How to confirm: the new run status is `success`, the failed-run alert sends a recovery message, and System health shows pass or warn only.

## A Salesforce or HubSpot sync failure

What you see: sync failure rate is warn or fail, or a sync command prints `failed`. The sync log has `result` of `failed` or `mismatch`.

Likely cause: auth error, a field rename, a missing Account, or a read-back that did not match.

Steps to fix:
1. Stay in dry-run first: `python3 scripts/sync_salesforce.py` or `python3 scripts/sync_hubspot.py`.
2. Auth errors: check that the token or username is set in `.env`. Do not print the secret. Salesforce SOAP login needs the Use Any API Auth permission.
3. Field changes: confirm the HubSpot custom properties and Salesforce `Company_Key__c`, `Plan_Tier__c`, and `Contract_Value__c` still exist.
4. Retryable failures: rerun the same sync. The write cap still applies. Use `--apply` only when writes are allowed.
5. A `mismatch` after write: stop and compare the read-back to the approved after value.

How to confirm: a new sync log row is `matched` or `already_applied`, and the sync failure rate check is pass.

## A stale approval

What you see: the stale approval count is above 0. The CRM patch plan tab lists stale fixes. The sync log result is `stale` with reason `STALE_LIVE_VALUE`.

Likely cause: the live Salesforce value changed after someone approved the old before value.

Steps to fix:
1. Open the stale fix. Compare the live value to the approved before value.
2. If the live value is now correct, reject the patch or leave it.
3. If Wardline should still write, approve again so the stored before value matches the live field.
4. Rerun `python3 scripts/sync_salesforce.py` in dry-run, then `--apply` if writes are allowed.

How to confirm: the patch is no longer stale, and the stale approval count is 0 or back under the warn line.

## Overdue follow-up tasks

What you see: the overdue follow-up count is above 0. The Routed signals tab shows Follow-up status Overdue. `python3 scripts/escalate_overdue_tasks.py` lists the same tasks.

Likely cause: a P1 task is still Not Started after its due date. In this synthetic pack, tasks stay open unless someone marks them complete.

Steps to fix:
1. Run `python3 scripts/escalate_overdue_tasks.py --as-of YYYY-MM-DD`.
2. The SDR lead checks net-new P1 tasks. CS checks account-save and expansion P1 tasks.
3. Complete the Salesforce Task, or record why it is still open.
4. Dry-run task sync: `python3 scripts/sync_salesforce_tasks.py`.

How to confirm: the overdue count drops, and the check is pass or under the fail line.

## A data freshness alert

What you see: data freshness is warn or fail, or an alert says there was no successful run in the last 26 hours.

Likely cause: the daily job did not run, the last run failed, or the newest inbound, usage, ticket, or partner file is older than the as-of date.

Steps to fix:
1. Check the last successful run time.
2. Confirm GitHub Actions ran `.github/workflows/daily-run.yml`.
3. Confirm the raw files for that as-of date exist, including the partner file for that day.
4. Rerun `python3 scripts/run_daily.py --as-of YYYY-MM-DD --dry-run`.

How to confirm: a successful run finished inside 26 hours, the newest source record is inside the window, and the freshness alert recovers.

## How to roll back a bad write

What you see: a Salesforce field is wrong after an applied patch, or a read-back did not match.

Likely cause: the wrong after value was written, or a later edit landed on the same field.

Steps to fix:
1. Find the sync `run_id` or `patch_id` in the sync log.
2. Dry-run the restore: `python3 scripts/rollback_salesforce.py --run-id <run-id>` or `--patch-id <patch-id>`.
3. If the live value still equals what Wardline wrote, set `SALESFORCE_ALLOW_WRITES=true` and pass `--apply`.
4. If the live value changed after the write, the row is `ROLLBACK_CONFLICT` and is left unchanged. Review it by hand.

How to confirm: the dry-run or apply log shows the before value restored, or a conflict that you reviewed.

## Who owns what

What you see: an alert fired and nobody is sure who acts.

Likely cause: ownership was never written down.

Steps to fix:
1. RevOps owns the daily run, health checks, CRM sync, stale approvals, freshness, and rollback.
2. The SDR lead owns overdue net-new P1 follow-up and outbound list quality.
3. CS owns overdue account-save and expansion follow-up, and red customer health review.
4. The person on point follows the matching section above and notes the `run_id`.

How to confirm: the owner named here has closed the alert or handed it on, and the recovery message has gone out.
