# Command reference

## PR summary

Pass a GitHub pull request URL or a quoted `owner/repo#number` reference. The `brief` subcommand is optional.

```sh
./oss-triage-checks 'litestar-org/polyfactory#945' --json
./oss-triage-checks brief --demo
```

The CLI returns its own JSON object. A PR summary includes `url`, `head`, `base`, `base_sha`, `target_sha`, `state`, `draft`, `mergeable`, `merge_state`, `review`, `review_requests`, `change_request_commits`, `unresolved_threads`, `unresolved_thread_ids`, `unresolved_thread_urls`, `outdated_thread_ids`, `ci`, `counts`, `skipped`, `neutral`, `rollup`, `first_failure`, `demo` and an ordered `actions` list. The first failure follows the sorted report, giving non-cancelled failures priority. Skip and neutral counts are subsets of `counts.UNKNOWN`. Avoid double-counting them.

`base_sha` keeps the PR's `baseRefOid`. The current branch tip comes from `baseRef.target.oid` in `target_sha`. A missing base ref returns a null target. Use the live tip for a current branch comparison. Neither value alone establishes a merge base, commit count or conflict.

| Action | What to check |
| --- | --- |
| `RESOLVE_CONFLICT` | GitHub detected a conflict with the base branch. |
| `CHECK_FAILURE` / `WAIT_CI` / `VERIFY_CI` | Inspect a failed, running or inconclusive check. |
| `CHECK_WORKFLOW` | Ask a maintainer to inspect an action-required workflow on this head. GitHub reported zero jobs for that suite. |
| `DRAFT` | The PR is still a draft. |
| `ADDRESS_CHANGES` | Check the requested changes against the current head. |
| `GET_REVIEW` / `REVIEW_REQUESTED` | A review is required. The second value means a request is already outstanding. |
| `CHECK_THREADS` | Read unresolved review discussions. These may include outdated lines. |
| `VERIFY_THREADS` | The thread list is partial. The unresolved count is null. |
| `MERGE_BLOCKED` | GitHub reported a block. Inspect the merge box for the reason. |
| `CHECK_BASE` | The PR branch is behind its base. Check project policy before updating it. |
| `VERIFY_BASE` | The live target ref is missing for an open PR. Verify the branch before comparing. |
| `VERIFY_REVIEWS` / `VERIFY_CONFLICTS` / `VERIFY_MERGE_STATE` | Recheck inconclusive review, conflict or merge information. |
| `CLOSED` / `MERGED` | Stop following up on this PR. |

A null review decision can occur when reviews are optional. A pending review request does not prove anyone has started reviewing. An unresolved thread does not identify the cause of a block.

### Failed and cancelled jobs

In `brief` and `repo`, `counts.FAIL` still includes cancellations. Subtract `cancelled` to get the other failures, including timeouts. For example, with four unsuccessful jobs and three cancellations, the terminal shows `1 failed, 3 cancelled`. The CI verdict and exit code stay the same.

`first_failure` gives the full job name. The terminal shortens long names and keeps the matrix suffix beside a link. `first_failure_url` comes from that exact CheckRun. It accepts GitHub Actions job links and legacy GitHub check links in the PR repository. A workflow overview, a classic status, a link with a query string or an absent job yields `null`. The CLI never substitutes another job's URL. If all failures are cancellations, the link can point to a cancelled job.

### Review threads

The summary reads up to 100 review threads, requesting each thread’s ID, resolution flag and first visible comment URL. Each page of checks must agree on the head, base, rollup, count and summarized review and merge signals. GitHub may change between requests. See the [GitHub PR field definitions](https://docs.github.com/en/graphql/reference/pulls) and [exit codes](README.md#use-it-in-a-script).

`unresolved_thread_ids` lists the opaque GitHub IDs of unresolved threads in sorted order. An empty list means none were open. A partial list makes both the count and IDs null. If the set or its verified links change between pages of checks, the summary stops with `INCOMPLETE`. No review text is requested.

In both PR summaries and repository scans, `unresolved_thread_urls` maps unresolved thread IDs to comment links on the same PR. Only links ending in `#discussion_r` followed by a positive integer are included. A thread can have an ID but no visible link. An empty object means no links were available. A partial thread list makes the map null.

In `brief` and `repo`, `outdated_thread_ids` is the sorted subset of open threads that GitHub marks as outdated. A partial thread list makes this field null. A change in outdated status across check pages stops the summary. Outdated threads still count as unresolved. The terminal prefers a link on a current line and labels a fallback link to an outdated one. Check the newer code before acting on that feedback. The saved-report diff tracks changes in this status for threads that remain open.

The terminal shows one available link in thread ID order. Use JSON to find all the links. Offline diffs compare thread membership and omit the URLs. An older report without links remains comparable.

### When the reviewer saw a different commit

On an open PR with `CHANGES_REQUESTED`, check what changed since the review before editing. For example, if the PR is at `aaaaaaa` and the report names `bbbbbbb`, compare those revisions and read the feedback on GitHub. A new commit alone cannot tell you which comments it addresses. Even zero unresolved threads can coexist with a change request.

In `brief`, a change request comes before inconclusive CI. Conflicts, a missing target branch, a workflow requiring action and failed or pending checks keep their priority. A request for review is a separate signal.

The summary and repository scan read up to ten latest reviews in the existing query, using only the state and commit ID. In JSON, `change_request_commits` contains the distinct sorted commit IDs of visible change requests. It is empty when there is no active change decision on an open PR. Under `CHANGES_REQUESTED`, a partial page, missing commit or lack of matching reviews yields `null`. The request stays visible. The offline diff marks coverage as limited when the relevant IDs are unavailable, including in earlier summaries.

### When no checks appear

For an open PR with zero check contexts, the summary and repository scan inspect up to ten check suites on the head commit in the same GraphQL read. For each workflow, the highest visible pull request run number and attempt take precedence. A completed `pull_request` run with `ACTION_REQUIRED` and zero check runs adds a link. The CLI does not infer why GitHub requested action or whether anyone should approve a run.

GitHub can omit the direct PR association for a fork. The link is evidence about the commit. If several PRs share that commit, verify the target on GitHub. An explicit link to a different PR is excluded. A partial suite list or ambiguous association leaves workflow coverage unknown.

The JSON field `workflow_actions` lists the matching runs as objects with `url` and `attempt`. Text shows the first link and the count of any others. An empty list means there is no recommendation, including when check contexts already exist. A null value means the evidence is incomplete. CI with no rollup stays `UNKNOWN` and the summary exits 2. In the queue, a run that needs attention takes priority over finishing a draft. Review feedback remains actionable alongside the run.

After someone acts, use the CI-only command to verify the **current** head and the jobs expected by that project. For example, these two projects used different job names in the December 13, 2026 snapshot. Replace the example PR and SHA with the ones you want to check. Review the current matrix before reusing these requirements.

```sh
./oss-triage pr 'akhenry/openmct-yamcs#563' --sha 6e8268cafa194558a0de18c5f46415d48831b045 --expect-prefix 'build (' 1 --require lint
./oss-triage pr 'litestar-org/polyfactory#952' --sha 7c86f53ab07e4392ea10baeb600f1d9013641dea --expect-prefix 'test (3.9,' 3 --require test_success
```

## Repository scan

```sh
./oss-triage repo --demo
./oss-triage repo litestar-org/polyfactory --limit 50 --json
```

Use `OWNER/REPO` or `--demo`. The scan walks the newest open PRs by creation time, eight per page. `--limit` accepts 1–100 and defaults to 50. The result has `repository`, `demo`, `total`, `scanned`, `truncated`, `annotations_partial`, CI `counts` by PR, `items`, `shared_issues` and `shared_failures`. A truncated scan covers only the reported prefix. A second read checks the open total, ordered numbers, heads, base revisions and live targets. A changed queue yields an error without items. CI and reviews can still change during a scan.

- Each item includes the PR summary plus `number`, `title`, `issues`, `failures`, `partial`, `next_actor` and `next_step`. The suggested actor is the author, reviewer, maintainer, an investigator or CI. No role is assigned. A conflict, draft or open review thread can take priority over a shared failure. See `actions` for all detected signals.
- Each PR covers up to 100 checks, 100 review threads and ten closing issue references. Look for `checks`, `threads`, `issues`, `reviews` or `workflows` in `partial`. The `reviews` flag marks incomplete change request evidence. The `workflows` flag marks incomplete workflow evidence for an empty check panel. A partial set of successful checks never returns PASS. Use the single PR command to page through up to 1,000 checks.
- `shared_issues` groups distinct PRs that GitHub links to the same issue for closure. A mention in prose can be missed. Compare implementations before treating them as duplicates.
- `failures` lists CheckRuns with the FAILURE conclusion. Counts also include cancelled jobs, timeouts and classic statuses. For grouping, the CLI compares up to three annotations on each of the first 100 distinct failed runs in batches of 20. Missing run nodes or results beyond those limits set `annotations_partial`. Exact matching failure messages after trimming yield a group with a safe `label`, PR numbers and one job example per PR. Plain process exit codes are ignored. Confirm the cause using the linked jobs. An empty group list does not rule out shared causes.

For example, the demo includes `{"url":"https://github.com/example/widgets/issues/5","prs":[10,8]}` in `shared_issues`. A limit of one leaves that list empty.

Exit 2 indicates an action or partial coverage. Exit 0 includes an empty queue. Exit 1 indicates invalid input, a failed read or inconsistent data. For example, `./oss-triage repo owner --json` returns `{"error":"INVALID_REPO","message":"Use OWNER/REPO."}` without a live call.

## Compare two reports

For PR summaries and repository scans, `diff` compares cancellation counts when both inputs contain `cancelled`. It omits job links. Older reports still compare on their shared fields and can miss a failure changing to a cancellation.

For empty check panels, `diff` compares `workflow_actions` as pairs of run ID and attempt number. Missing coverage, including older summaries without this evidence, limits the comparison. A disappearing link alone cannot confirm a successful run.

Use `diff BEFORE AFTER` to compare saved CLI JSON. The first report is the baseline. The command never calls GitHub or writes a file. The shell redirection in this example creates the files. Choose unused names in a private directory. Saving a report can return 2 with useful JSON when a PR needs attention.

```sh
./oss-triage 'litestar-org/polyfactory#945' --json > before.json
# Run the second check later.
./oss-triage 'litestar-org/polyfactory#945' --json > after.json
./oss-triage diff before.json after.json
./oss-triage diff before.json after.json --json
```

One argument can be `-` for standard input. With two saved files, even a machine without `gh` can compare them. Try `./oss-triage diff --demo` for a built-in example.

| Inputs | What changes are reported |
| --- | --- |
| Two PR summaries | Head, base, branch tip, PR and draft state, CI verdict and counts, skipped and neutral totals, first failure, review decision, reviewed commits for change requests, request count, unresolved thread count, membership and outdated status, and GitHub merge signals |
| Two `repo` scans | Summary fields per PR plus closing issue references, failed CheckRun changes, partial fields and entries entering or leaving the scan |
| Two `pr` reports | Head, CI and rollup, counts, requested checks, expected groups and individual job results or IDs |

Both reports must use the same command mode and repository, and the same PR for individual reports. Demo data is separate from live data. PR numbers, job types and exact job names identify rows. Titles, PR ordering, provider URLs, annotations, suggested roles and derived group labels are outside the comparison. A summary can miss a job swap when the counts and first failure stay the same. Save CI-only reports when job identity matters.

A changed job ID is a clue. Confirm reruns in GitHub Actions. In a repository scan only failed CheckRuns have individual IDs. A job missing from the failure list could be pending, cancelled or absent. In CI-only mode, duplicate names preserve the complete list of results. Human output shows up to eight changed job groups per PR and omits ID-only churn on a new head. JSON retains every tracked change.

When the set of unresolved threads changes, the PR's diff entry includes `threads` with `added` and `removed` counts. For example, `unresolved threads +1 / -1` means one thread entered the set and one left. Check GitHub for context. A thread could have reopened or become hidden. The comparison omits IDs and cannot detect new replies within an unchanged thread.

For threads open in both reports, `thread_status` appears when at least one thread changes between current and outdated. Its `became_outdated` and `became_current` counts can both be positive, even when the total number of outdated threads stays the same. Newly added and removed threads only count toward membership changes. Neither transition establishes that the reviewer accepted a fix.

Reports from before 0.11 with known open thread IDs but no `outdated_thread_ids` give limited coverage and exit 2. The comparison skips status changes for that PR and still compares membership. When present, the outdated IDs must be unique and belong to the open set. A partial thread list requires a null status list.

Older reports with a positive thread count and no IDs give limited coverage and exit 2. A zero count still identifies the empty set. If either set is unknown, the comparison omits `threads` and still shows any change in the reported count.

**Reading the result**

- Exit 0 means the tracked values are unchanged with no reported coverage limits. An unchanged PR may still be blocked.
- Exit 2 means at least one change or a limit in either report. Truncated scans, partial lists, incomplete annotations and unavailable thread counts are flagged. Version 0.3 summaries lack `target_sha`. The tool flags this gap and compares the other fields.
- Exit 1 means the reports are incompatible, invalid or unreadable. Each input must be a local UTF-8 JSON report up to 8 MiB. Error reports are rejected. The tool cannot authenticate saved data or verify when it was collected.

The JSON result contains `mode`, `repository`, `number` (null for a repository), `demo`, before and after counts, `limited`, `limits`, `unchanged` and `changes`. Each change has a PR number, URL, head and status. A `changed` item gives `fields` with before/after values and `jobs` with result lists, `ids_changed` and `results_reassigned`. The latter identifies different results across the same IDs when the totals stayed equal. For `entered_scan` and `left_scan`, the head comes from the side where that PR was visible. Visibility changes alone cannot establish that a PR was opened, closed or merged.

Keep inputs and output private when names, check labels or references are sensitive. The tool omits raw PR titles and job URLs from comparisons.

## CI-only mode

Verify one pull request's CI at a specific commit. Pass a GitHub PR link or use `owner/repo#number`. Each invocation reads one
snapshot and exits. There is no background watcher.

### Quick start

Run from this directory with Python 3.9 or newer. The demo works offline.

```sh
./oss-triage-checks --help
./oss-triage-checks --demo doctor
./oss-triage-checks --demo pr --require test_success
```

For live checks, use the GitHub CLI (`gh`) with an existing github.com login.
Use the full 40-character SHA for a strict pin. Short prefixes compare only
the supplied characters.

```sh
./oss-triage-checks doctor
./oss-triage-checks pr 'litestar-org/polyfactory#945' --sha 316d9957e957bd0681c091ff8743014acefdfcd6 \
  --require 'test (3.9, 1.10, 2)' --require 'test (3.9, 2.0, 1.4)' \
  --require 'test (3.9, 2.0, 2)' --require test_success
```

## Verify a group of jobs

When the question is "Did all three Python 3.9 jobs and test_success pass?",
you can specify the expected matrix size. Quote the prefix so the shell
preserves its spaces and punctuation.

```sh
./oss-triage-checks pr 'litestar-org/polyfactory#945' --sha 316d995 \
  --expect-prefix 'test (3.9,' 3 --require test_success
```

- `--require NAME` matches an exact, case-sensitive label. Repeat for multiple jobs.
- `--expect-prefix PREFIX COUNT` requires precisely that many matches with distinct
  names. A renamed variant may still match the prefix. For a fixed list use
  the exact labels instead. Repeated names remain separate rows.
- By default you see all problems and the jobs you asked about. Use `--all`
  to discover successful jobs. Any failing check still affects the verdict.
- `--sha` accepts 7–40 hex characters. A mismatch stops the read with the actual
  head and no job verdict. Omit it to read the current head.

## Interpret the CI-only result

| Exit | Result | Meaning |
| --- | --- | --- |
| 0 | PASS | GitHub's rollup and every reported check succeeded. All requested names and counts matched. |
| 2 | FAIL | A failure, cancellation, timeout or other failed check needs attention. |
| 2 | WAIT | Checks are queued, pending or running. |
| 2 | UNKNOWN | Missing, skipped, neutral or unrecognized results, or a group mismatch, prevent confirmation. |
| 3 | HEAD_MOVED | The head differs from the supplied SHA. |
| 1 | Error | Invalid input, network or permission error, changing pages, or incomplete response. |

The `--demo pr` example includes a failure and deliberately exits 2. When multiple problems
coexist, the summary gives priority to FAIL, then WAIT, then UNKNOWN. Read
the individual rows and missing names too. A successful `doctor` or `query`
also exits 0.

The read covers GitHub's current head rollup, including check runs and classic
commit statuses. Pagination stops after ten pages of 100 contexts. Each page
must agree on PR URL, head, commit, count and rollup. Duplicate IDs and partial
responses abort the check. GitHub can change between requests. A snapshot
doesn't prove a rerun occurred, show the reason for an absent job, identify
branch protection rules, or establish merge readiness.

## Script output and privacy

```sh
./oss-triage-checks --json doctor
./oss-triage-checks --json query 'litestar-org/polyfactory#945'
./oss-triage-checks --json pr 'litestar-org/polyfactory#945' --require test_success
```

Each command emits one JSON object on stdout with `--json`. Handle nonzero
exit codes before consuming fields. `doctor` reports version, Python, mode,
auth source and viewer when available. `query` prints the fixed CI-only GraphQL query
and variables offline. `pr` includes `url`, `head`, `demo`, `rollup`, `decision`,
`counts`, `missing`, `groups` and all `jobs`. Each job has its ID, kind, label
(`name`), result, decision, user-requested flag (`required`) and optional link.
The flag only records what you requested. Errors carry `error` and `message`,
plus the expected and current heads on a mismatch.

For example, `./oss-triage 'owner/repo#0' --json` exits 1 without contacting GitHub.

```json
{"error": "INVALID_PR", "message": "Use a github.com pull request URL or OWNER/REPO#NUMBER."}
```

The only live calls are fixed GraphQL reads to github.com, with a 20-second
timeout per request. The tool inherits the GitHub CLI environment or saved
login. It never asks for a token, prints raw API errors, reads logs or follows
job links. Only recognized GitHub action URLs are shown. Output can still
contain private repository names, PR titles, issue links and job labels.

## Run anywhere

For a temporary setup, keep the launchers and `pr_checks.py` together and run
`export PATH="$PWD:$PATH"` from the extracted directory.

On macOS and Linux, `python3 -IB install.py` copies the CLI to
`~/.local/bin/oss-triage`. The command uses `python3` on your PATH. Add
`~/.local/bin` to PATH or call the command by its full path. For the older
`oss-triage-checks` name, use `make install-local`.

Both methods refuse to replace existing files or symlinks. To try a newer
version alongside yours, use `python3 -IB install.py --bin-dir "$HOME/triage-preview"`
and run `"$HOME/triage-preview/oss-triage" --version`. The destination must support
hard links. You can always run `python3 -IB pr_checks.py` from the extracted folder.
The demo and unit tests require only Python. Live queries also need `gh`.

```sh
python3 -B -m unittest discover -v
```
