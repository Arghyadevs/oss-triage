# Contributing to oss-triage

Start with a case where a contributor would make a different decision after seeing the report. Small examples and regression tests are especially useful.

## Reproduce a misleading result

The most useful bug report shows where the CLI and the GitHub pull request page disagree for the **same commit**.

1. Record the CLI version, time, and whether you used the PR summary or the CI-only command.
2. Record the expected result and the actual exit code. Include the head SHA and public PR link only when safe to share.
3. Mention any changes to the base branch, reviews or CI between reads. A head SHA alone cannot freeze those signals.
4. Leave out tokens, private links, personal information, full job logs and raw API responses.

## Run the tests

From the project root, run

```sh
python3 -B -m unittest discover -v
```

No sign-in, network access or additional packages are required. The tests use synthetic PRs. Start with a failing regression in `test_brief.py` for summary behavior, `test_queue.py` for repository scans, `test_checks.py` for CI-only behavior or `test_diff.py` for saved report comparisons.

## Verify a source release

Run `make dist` or `python3 -B build_release.py` to create the source ZIP and SHA-256 file in `dist/`. On macOS verify it with `(cd dist && shasum -a 256 -c *.sha256)`. On Linux use `(cd dist && sha256sum -c *.sha256)`.

The builder packages only files listed in `build_release.py`, using fixed timestamps, file modes and order. Include new source files in that list. Work from a clean checkout. If your source changes, move earlier artifacts out of `dist/` before rebuilding. Extract the archive into a new folder and rerun the tests there.

## Review checklist

- Keep live reads limited to the requested PR or repository and the existing GitHub CLI identity. Keep raw annotations out of output.
- Test the success case and the corresponding missing or inconsistent data case.
- Preserve head verification across pages and CI-only exit codes.
- Explain the evidence behind an action. Avoid inferring who caused a failure or which rule blocked a merge.
- Keep labels and branch names out of executable shell commands. Never put credentials in a fixture.
- Update the command reference for changes to JSON fields or exit behavior.

The maintainer reviews changes and decides what ships in the upstream release. Running a local check never authorizes a comment, rerun, push or merge.
