"""Repository-level read-only triage, tested without credentials or network."""
import contextlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import pr_checks as cli
from test_brief import response, threads
from test_checks import JOB_URL, invoke, job


def pull(n, *jobs, issues=(), state="SUCCESS", **signals):
    pr = response(*jobs, state=state, meta=signals)["repository"]["pullRequest"]
    pr.update(number=n, title=f"Change {n}", url=f"https://github.com/example/widgets/pull/{n}",
              closingIssuesReferences=dict(totalCount=len(issues), nodes=[dict(url=i) for i in issues]))
    return pr


def queue(*prs, more=None, total=None):
    return {"repository": {"nameWithOwner": "example/widgets", "pullRequests": {
        "totalCount": len(prs) if total is None else total, "nodes": list(prs),
        "pageInfo": {"hasNextPage": bool(more), "endCursor": more}}}}


def annotation(uid, message):
    return dict(id=uid, annotations=dict(totalCount=1, nodes=[
        dict(annotationLevel="FAILURE", message=message)]))


class QueueTests(unittest.TestCase):
    def test_limited_demo_reports_how_many_prs_were_omitted(self):
        for limit, warning in (
            (1, "Limited scan. 3 PRs outside this scan. Groups cover only the PRs shown."),
            (3, "Limited scan. 1 PR outside this scan. Groups cover only the PRs shown."),
            (4, None),
        ):
            with self.subTest(limit=limit):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    cli.render_queue(cli.demo_queue(limit))
                warnings = [line for line in output.getvalue().splitlines()
                            if line.startswith("Limited scan.")]
                self.assertEqual(warnings, [warning] if warning else [])

    def test_queue_shows_the_failed_job_and_separates_cancellations(self):
        pr = pull(9, job("build", "CANCELLED", "a"), job("unit", "TIMED_OUT", "b"),
                  state="FAILURE")
        with patch.object(cli, "graphql", side_effect=[queue(pr), queue(pr)]) as api:
            code, report = invoke("repo", "example/widgets")
        item, = report["items"]
        self.assertEqual((code, item["first_failure"], item["failures"]), (2, "unit", []))
        self.assertEqual((item.get("first_failure_url"), api.call_count), (JOB_URL, 2))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.render_queue(report)
        self.assertIn("1 failed, 1 cancelled", output.getvalue())
        self.assertIn("Check unit · " + JOB_URL, output.getvalue())

    def test_queue_renders_the_available_thread_link_for_each_pr(self):
        def item(number):
            review = threads(False, False)
            pr = pull(number, job(), reviewThreads=review)
            review["nodes"][0]["comments"] = {"nodes": []}
            review["nodes"][1]["comments"] = {"nodes": [{"url": pr["url"] + "#discussion_r99"}]}
            return pr

        data = queue(item(9), item(8))
        with patch.object(cli, "graphql", side_effect=[data, data]) as api:
            code, result = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        self.assertEqual(api.call_count, 2)
        self.assertIn("comments(first: 1)", api.call_args_list[0].args[0])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.render_queue(result)
        for row in result["items"]:
            link = row["url"] + "#discussion_r99"
            self.assertEqual(row["unresolved_thread_urls"], {"1": link})
            self.assertEqual(row["unresolved_threads"], 2)
            self.assertEqual(row["next_actor"], "author")
            self.assertEqual(output.getvalue().count(link), 1)

    def test_queue_marks_an_outdated_fallback_link(self):
        review = threads(False, False)
        pr = pull(9, job(), reviewThreads=review)
        link = pr["url"] + "#discussion_r98"
        review["nodes"][0].update(isOutdated=True, comments={"nodes": [{"url": link}]})
        data = queue(pr)
        with patch.object(cli, "graphql", side_effect=[data, data]):
            code, result = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.render_queue(result)
        self.assertIn("2 unresolved threads (1 outdated)", out.getvalue())
        self.assertIn("Outdated link · " + link, out.getvalue())
        self.assertIn("isOutdated", cli.QUEUE_QUERY)
        self.assertNotIn("isOutdated", cli.QUERY)

    def test_annotation_node_ids_use_a_json_array(self):
        # gh's plain string form field receives one literal string for a list of IDs.
        result = {"data": {"nodes": [annotation("a", "same"), annotation("b", "same")]}}
        proc = subprocess.CompletedProcess([], 0, json.dumps(result).encode())
        with patch.object(cli.subprocess, "run", return_value=proc) as run:
            cli.failure_signatures(["a", "b"])
        call = run.call_args
        self.assertEqual(call.args[0][-2:], ["--input", "-"])
        payload = json.loads(call.kwargs["input"])
        self.assertEqual(payload["variables"]["ids"], ["a", "b"])
        self.assertNotIn("mutation", payload["query"])

    def test_related_issues_and_matching_diagnostics_are_independent(self):
        issue = "https://github.com/example/widgets/issues/77"
        data = queue(pull(9, job("3.9 postgres", "FAILURE", "a"), state="FAILURE", issues=[issue]),
                     pull(8, job("3.9 sqlite", "FAILURE", "b"), state="FAILURE"),
                     pull(7, job(), issues=[issue], reviewDecision="REVIEW_REQUIRED",
                          reviewRequests={"totalCount": 1}))
        error = "Build image unavailable for this platform. Private detail."
        failures = {"nodes": [annotation("a", error), annotation("b", error)]}
        with patch.object(cli, "graphql", side_effect=[data, failures, data]):
            code, result = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        self.assertEqual(result["shared_issues"], [{"url": issue, "prs": [9, 7]}])
        self.assertEqual(result["shared_failures"][0]["prs"], [9, 8])
        self.assertNotIn("Private detail", str(result))
        self.assertEqual(result["items"][-1]["next_actor"], "reviewer")

    def test_generic_exit_code_does_not_connect_unrelated_prs(self):
        data = queue(*[pull(n, job("test", "FAILURE", str(n)), state="FAILURE") for n in (9, 8)])
        noise = {"nodes": [annotation(str(n), "Process completed with exit code 1.") for n in (9, 8)]}
        with patch.object(cli, "graphql", side_effect=[data, noise, data]):
            code, result = invoke("repo", "example/widgets")
        self.assertEqual((code, result["shared_failures"]), (2, []))

    def test_failed_setup_outranks_alphabetically_earlier_cancellation(self):
        data = queue(pull(1, job("3.10", "CANCELLED", "a"), job("3.9", "FAILURE", "b"),
                          job("test_success", "FAILURE", "c"), state="FAILURE"))
        annotations = {"nodes": [annotation("b", "Missing 3.9"), annotation("c", "No result")]}
        with patch.object(cli, "graphql", side_effect=[data, annotations, data]):
            code, report = invoke("repo", "example/widgets")
        self.assertEqual((code, report["items"][0]["first_failure"]), (2, "3.9"))
        self.assertEqual(report["items"][0]["counts"]["FAIL"], 3)

    def test_paged_results_recheck_the_same_heads_and_limit(self):
        a, b = pull(3, job()), pull(2, job())
        pages = [queue(a, more="one", total=3), queue(b, more="two", total=3)]
        with patch.object(cli, "QUEUE_PAGE", 1), patch.object(
                cli, "graphql", side_effect=pages * 2) as calls:
            code, r = invoke("repo", "example/widgets", "--limit", "2")
        self.assertEqual((code, r["scanned"], r["total"], r["truncated"]), (2, 2, 3, True))
        self.assertEqual([c.args[1].get("cursor") for c in calls.call_args_list],
                         [None, "one", None, "one"])
        for c in calls.call_args_list:
            self.assertTrue(c.args[0].startswith("query "))
            self.assertNotIn("mutation", c.args[0])
            self.assertIn("baseRef { target { oid } }", c.args[0])

    def test_changed_prefix_discards_the_report(self):
        first = queue(pull(7, job()))
        for changed in (queue(), queue(pull(8, job())), queue(pull(7, job(), headRefOid="d"*40)),
                        queue(pull(7, job(), baseRef={"target": {"oid": "d"*40}}))):
            with patch.object(cli, "graphql", side_effect=[first, changed]):
                code, r = invoke("repo", "example/widgets")
            self.assertEqual((code, r["error"]), (1, "QUEUE_MOVED"))
            self.assertNotIn("items", r)

    def test_duplicate_or_inconsistent_rows_fail_closed(self):
        bad = pull(7, job(), headRefOid="f"*40)
        pr = pull(7, job())
        for broken in [queue(bad), queue(pr, pr), queue(pr, total=2),
                       queue(pr, pull(8, job(), baseRef={"target": {"oid": "e"*40}})),
                       queue(pull(7, job(), issues=["https://elsewhere.example/private"])),
                       queue(pull(7, job(), job())), queue(pr, more="no")]:
            with patch.object(cli, "graphql", return_value=broken):
                code, r = invoke("repo", "example/widgets")
            self.assertEqual((code, r["error"]), (1, "INCOMPLETE"))
            self.assertNotIn("items", r)

    def test_partial_checks_threads_or_links_are_visible(self):
        p = pull(7, *(job(uid=str(i)) for i in range(100)))
        p["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"].update(
            totalCount=101, pageInfo={"hasNextPage": True})
        p["reviewThreads"].update(totalCount=101, pageInfo={"hasNextPage": True},
                                  nodes=[dict(id=str(i), isResolved=True, isOutdated=False) for i in range(100)])
        p["closingIssuesReferences"].update(totalCount=11, nodes=[
            dict(url=f"https://github.com/example/widgets/issues/{i}") for i in range(1, 11)])
        with patch.object(cli, "graphql", return_value=queue(p)):
            code, r = invoke("repo", "example/widgets")
        row = r["items"][0]
        self.assertEqual((code, row["ci"], row["unresolved_threads"]), (2, "UNKNOWN", None))
        self.assertEqual(row["partial"], ["checks", "threads", "issues"])

    def test_partial_review_evidence_keeps_the_author_action(self):
        data = queue(pull(7, job(), reviewDecision="CHANGES_REQUESTED", latestReviews=None))
        with patch.object(cli, "graphql", return_value=data):
            code, report = invoke("repo", "example/widgets")
        row = report["items"][0]
        self.assertEqual((code, row["next_actor"], row["partial"]), (2, "author", ["reviews"]))
        self.assertEqual(row["actions"], ["ADDRESS_CHANGES"])
        self.assertTrue(cli.report_diff(report, report)["limited"])

    def test_different_next_actors_and_no_untrusted_display_codes(self):
        data = queue(pull(6, job(), isDraft=True), pull(5, job(), mergeStateStatus="BLOCKED"),
                     pull(4, job(), reviewDecision="CHANGES_REQUESTED"), pull(3, state=None),
                     pull(2, job(result=None, status="QUEUED"), state="PENDING"),
                     pull(1, job(), mergeable="CONFLICTING", mergeStateStatus="DIRTY"))
        data["repository"]["pullRequests"]["nodes"][0]["title"] = "escape\x1b[2J\ntext"
        with patch.object(cli, "graphql", return_value=data):
            code, r = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        self.assertEqual([i["next_actor"] for i in r["items"]],
                         ["author", "maintainer", "author", "investigator", "ci", "author"])
        self.assertNotIn("\x1b", r["items"][0]["title"])
        self.assertEqual(r["counts"], {"PASS": 4, "WAIT": 1, "UNKNOWN": 1, "FAIL": 0})

    def test_alert_requires_distinct_prs_and_complete_node_identity(self):
        data = queue(pull(1, job("a", "FAILURE", "a"), job("b", "FAILURE", "b"), state="FAILURE"))
        same = [annotation("a", "same"), annotation("b", "same")]
        for notes, expected in [(same, 2), ([None, same[1]], 2), (same[::-1], 1), ([], 1)]:
            with patch.object(cli, "graphql", side_effect=[data, {"nodes": notes}, data]):
                code, r = invoke("repo", "example/widgets")
            self.assertEqual(code, expected)
            if code == 2:
                self.assertEqual(r["shared_failures"], [])
                self.assertEqual(r["annotations_partial"], None in notes)

    def test_message_group_is_helpful_without_echoing_the_annotation(self):
        msg = ("The version '3.9' with architecture 'x64' was not found for Ubuntu 26.04.\n"
               "See https://raw.githubusercontent.com/actions/python-versions/main/manifest?secret")
        data = queue(*(pull(n, job("python", "FAILURE", str(n)), state="FAILURE") for n in [1, 2]))
        other = {"nodes": [annotation(str(n), msg) for n in [1, 2]]}
        with patch.object(cli, "graphql", side_effect=[data, other, data]):
            code, r = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        self.assertEqual(r["shared_failures"][0]["label"], "Python 3.9 unavailable on Ubuntu 26.04 x64")
        self.assertEqual(r["items"][0]["next_actor"], "maintainer")
        self.assertNotIn("secret", str(r))

    def test_demo_and_invalid_input_need_no_login(self):
        with patch.object(cli, "graphql", side_effect=AssertionError):
            code, r = invoke("--demo", "repo")
            self.assertEqual((code, r["demo"], r["scanned"]), (2, True, 4))
            self.assertEqual(r["shared_failures"][0]["prs"], [10, 9])
            self.assertEqual(r["shared_issues"][0]["prs"], [10, 8])
            for args in [(), ("a/b#9",), ("a/..",), ("a/b","--demo"), ("--demo","--limit","0"),
                         ("a/b", "--limit", "101"), ("https://other.invalid/private",)]:
                code, r = invoke("repo", *args)
                self.assertEqual(code, 1)
                self.assertNotIn("private", str(r))

    def test_no_open_prs(self):
        with patch.object(cli, "graphql", return_value=queue()):
            code, r = invoke("repo", "example/widgets")
        self.assertEqual((code, r["scanned"], r["items"]), (0, 0, []))
