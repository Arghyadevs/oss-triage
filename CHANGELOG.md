# Changelog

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
