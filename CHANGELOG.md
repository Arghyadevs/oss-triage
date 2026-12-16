# Changelog

## 0.13.0

- Install a standalone `oss-triage` command on macOS or Linux with `python3 -IB install.py`. The installer uses only local files and refuses to replace an existing command. The legacy Make target keeps its original name and destination.
- See the demo queue, compare checks with next steps and follow three public code reviews. CLI verdicts, exit codes and live queries are unchanged.

## 0.12.0 — local candidate

- See when an open review thread becomes outdated or current between two saved PR summaries or repository scans. The offline diff counts changes in both directions, even when the total stays the same. Older reports with open threads and no status data flag limited coverage.

## 0.11.0 — local candidate

- Prefer a review comment on a current line in PR summaries and repository scans. Count outdated conversations separately within the unresolved total and flag links to older lines. CI-only output and exit codes stay the same.

## 0.10.0 — local candidate

- Open the selected failed job from a PR summary or repository scan. The link follows the exact job even when another check has the same name. The CLI uses the existing check data.
- See failures and cancellations separately. Saved reports can now reveal a cancellation replacing a failure even when the job name and failure total stay the same. CI verdicts and exit codes are unchanged.

## 0.9.0 — local candidate

- Jump from a PR summary or repository scan to an unresolved review comment. The terminal shows one link per PR, and JSON maps thread IDs to available links. The query requests only the first comment URL in each thread, without fetching review text or adding calls.
- Keep the unresolved count when a link is missing or points outside the PR. A link change between pages of checks stops the summary. Offline comparisons still omit thread IDs and links.

## 0.8.0 — local candidate

- Detect when one review thread leaves the unresolved set and another enters, even on the same PR head with the same count. Summaries and repository scans save `unresolved_thread_ids`. The offline diff shows only the number added and removed.
- Reject a paginated summary if unresolved thread IDs change between pages. Comparing an older report with a positive count and no IDs now warns about limited coverage and exits 2. No new GitHub queries or permissions are needed.

## 0.7.0 — local candidate

- Check explicit change requests before investigating inconclusive CI in a PR summary. When the review is on a different commit, compare it with the current head. Workflow and thread warnings remain visible.
- Show reviewed commit IDs in `brief` and `repo`, and track changes to those IDs in `diff`. A missing or partial review history keeps the request open. The CI-only query and exit codes are unchanged.

## 0.6.0 — local candidate

- On open PRs with no checks, `brief` and `repo` can identify a GitHub Actions run on the same head that ended with `ACTION_REQUIRED` and zero jobs. CI stays unknown. Inspect the run before deciding what to do.
- Compare run IDs and attempts in saved reports with `diff`. Incomplete workflow evidence on an empty check panel limits the comparison. The CI-only command keeps its original query and exit codes.

## 0.5.0 — local candidate

- Compare two saved summaries, repository scans or CI-only reports with `diff BEFORE AFTER`. Use `-` for one piped input or `diff --demo` to try it offline.
- Track changes on the same commit, including review decisions, unresolved thread counts and replacement job IDs. An item leaving a scan has an unknown outcome.
- Exit 2 signals changes or limited coverage. The command accepts earlier 0.3 summaries with an explicit warning for the missing live branch tip. Existing commands and their exit codes are unchanged.

## 0.4.0 — local candidate

- Use `repo OWNER/REPO` for a bounded read of open pull requests. Compare repeated failure annotations and shared closing issues. Each PR includes a suggested next step. Try `repo --demo` offline.
- PR summaries preserve `base_sha` and add `target_sha` for the live base branch tip. A missing target adds `VERIFY_BASE` on open PRs. Results from changing branch tips across pages are rejected.
- A failed check now takes precedence over a cancellation in `first_failure`. Check counts and CI-only exit behavior are unchanged.

## 0.3.0 — first standalone version

- Run `./oss-triage 'owner/repo#123'` for a one-line summary. The original `oss-triage-checks` launcher remains available.
- See skipped and neutral counts even when GitHub reports a successful rollup. The summary still asks you to verify the project's requirements.

- A PR summary now reports GitHub's merge gate independently of CI and conflict detection. An approved PR with successful checks and a reported block exits 2.
- Summaries distinguish an outstanding review request from a missing request. They include the unresolved thread count when the complete list is available.
- JSON gains `merge_state`, `review_requests`, `unresolved_threads`, `skipped` and `neutral`. Existing CI-only invocations keep their previous query and exit behavior.
- When upgrading from the 0.2.0 preview, check scripts that assume a fixed list of actions or expect the old summary to exit 0 on an approved but blocked PR.

## 0.2.0 — earlier CLI preview

- One-line PR summaries, review decisions, conflicts and head-pinned JSON.

## 0.1.0 — earlier CI utility

- Exact check labels, matrix sizes, job-level reporting and an offline demo.
