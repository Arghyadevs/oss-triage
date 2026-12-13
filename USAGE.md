# Command reference

## PR summary

Pass a GitHub pull request URL or a quoted `owner/repo#number` reference. The `brief` subcommand is optional.

```sh
./oss-triage-checks 'litestar-org/polyfactory#945' --json
./oss-triage-checks brief --demo
```

The CLI returns its own JSON object. A PR summary includes `url`, `head`, `base`, `base_sha`, `target_sha`, `state`, `draft`, `mergeable`, `merge_state`, `review`, `review_requests`, `unresolved_threads`, `ci`, `counts`, `skipped`, `neutral`, `rollup`, `first_failure`, `demo` and an ordered `actions` list. The first failure follows the sorted report, giving non-cancelled failures priority. Skip and neutral counts are subsets of `counts.UNKNOWN`. Avoid double-counting them.

`base_sha` keeps the PR's `baseRefOid`. The current branch tip comes from `baseRef.target.oid` in `target_sha`. A missing base ref returns a null target. Use the live tip for a current branch comparison. Neither value alone establishes a merge base, commit count or conflict.

| Action | What to check |
| --- | --- |
| `RESOLVE_CONFLICT` | GitHub detected a conflict with the base branch. |
| `CHECK_FAILURE` / `WAIT_CI` / `VERIFY_CI` | Inspect a failed, running or inconclusive check. |
| `DRAFT` | The PR is still a draft. |
| `ADDRESS_CHANGES` | Reviewers requested changes. |
| `GET_REVIEW` / `REVIEW_REQUESTED` | A review is required. The second value means a request is already outstanding. |
| `CHECK_THREADS` | Read unresolved review discussions. These may include outdated lines. |
| `VERIFY_THREADS` | The thread list is partial. The unresolved count is null. |
| `MERGE_BLOCKED` | GitHub reported a block. Inspect the merge box for the reason. |
| `CHECK_BASE` | The PR branch is behind its base. Check project policy before updating it. |
| `VERIFY_BASE` | The live target ref is missing for an open PR. Verify the branch before comparing. |
| `VERIFY_REVIEWS` / `VERIFY_CONFLICTS` / `VERIFY_MERGE_STATE` | Recheck inconclusive review, conflict or merge information. |
| `CLOSED` / `MERGED` | Stop following up on this PR. |

A null review decision can occur when reviews are optional. A pending review request does not prove anyone has started reviewing. An unresolved thread does not identify the cause of a block.

The summary reads up to 100 review threads, using only their IDs and resolution flags. Each page of checks must agree on the head, base, rollup, count and summarized review and merge signals. GitHub may change between requests. See the [GitHub PR field definitions](https://docs.github.com/en/graphql/reference/pulls) and [exit codes](README.md#use-it-in-a-script).

## Repository scan

```sh
./oss-triage repo --demo
./oss-triage repo litestar-org/polyfactory --limit 50 --json
```

Use `OWNER/REPO` or `--demo`. The scan walks the newest open PRs by creation time, eight per page. `--limit` accepts 1–100 and defaults to 50. The result has `repository`, `demo`, `total`, `scanned`, `truncated`, `annotations_partial`, CI `counts` by PR, `items`, `shared_issues` and `shared_failures`. A truncated scan covers only the reported prefix. A second read checks the open total, ordered numbers, heads, base revisions and live targets. A changed queue yields an error without items. CI and reviews can still change during a scan.

- Each item includes the PR summary plus `number`, `title`, `issues`, `failures`, `partial`, `next_actor` and `next_step`. The suggested actor is the author, reviewer, maintainer, an investigator or CI. No role is assigned. A conflict, draft or open review thread can take priority over a shared failure. See `actions` for all detected signals.
- Each PR covers up to 100 checks, 100 review threads and ten closing issue references. Look for `checks`, `threads` or `issues` in `partial`. A partial set of successful checks never returns PASS. Use the single PR command to page through up to 1,000 checks.
- `shared_issues` groups distinct PRs that GitHub links to the same issue for closure. A mention in prose can be missed. Compare implementations before treating them as duplicates.
- `failures` lists CheckRuns with the FAILURE conclusion. Counts also include cancelled jobs, timeouts and classic statuses. For grouping, the CLI compares up to three annotations on each of the first 100 distinct failed runs in batches of 20. Missing run nodes or results beyond those limits set `annotations_partial`. Exact matching failure messages after trimming yield a group with a safe `label`, PR numbers and one job example per PR. Plain process exit codes are ignored. Confirm the cause using the linked jobs. An empty group list does not rule out shared causes.

For example, the demo includes `{"url":"https://github.com/example/widgets/issues/5","prs":[10,8]}` in `shared_issues`. A limit of one leaves that list empty.

Exit 2 indicates an action or partial coverage. Exit 0 includes an empty queue. Exit 1 indicates invalid input, a failed read or inconsistent data. For example, `./oss-triage repo owner --json` returns `{"error":"INVALID_REPO","message":"Use OWNER/REPO."}` without a live call.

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

Keep the launchers and `pr_checks.py` together. For this terminal session
only, run `export PATH="$PWD:$PATH"` from the extracted directory. Alternatively,
`make install-local` creates a standalone copy in `~/.local/bin` and refuses to
replace an existing path. Add that directory to your PATH if you use the copy.
The demo and unit tests require only Python. Live queries also need `gh`.

```sh
python3 -B -m unittest discover -v
```
