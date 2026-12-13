"""A missing check rollup is not a failure or proof that a maintainer must approve."""
import contextlib
import io
import unittest
from unittest.mock import patch

import pr_checks as cli
from test_brief import REF, response, reviews
from test_checks import URL, invoke, job
from test_queue import pull, queue


RUN = "https://github.com/example/widgets/actions/runs/23"


def suite(run=23, number=2, attempt=1, event="pull_request", workflow="ci", **overrides):
    item = dict(status="COMPLETED", conclusion="ACTION_REQUIRED", checkRuns={"totalCount": 0},
                matchingPullRequests={"totalCount": 0, "nodes": []},
                workflowRun=dict(workflow={"id": workflow}, event=event, runNumber=number,
                                 runAttempt=attempt, url=RUN[:-2] + str(run)))
    item.update(overrides)
    return item


def attach(pr, *suites, total=None):
    pr["commits"]["nodes"][0]["commit"]["checkSuites"] = dict(
        totalCount=len(suites) if total is None else total, nodes=list(suites))
    return pr


class WorkflowTests(unittest.TestCase):
    def brief(self, *suites, total=None, signals=None):
        data = response(state=None, meta=signals)
        attach(data["repository"]["pullRequest"], *suites, total=total)
        with patch.object(cli, "graphql", return_value=data) as reads:
            code, report = invoke(REF)
        self.assertEqual(reads.call_count, 1)
        self.assertEqual(code, 2, report)
        return report

    def test_action_required_is_visible_even_on_a_draft(self):
        report = self.brief(suite(), signals={"isDraft": True, "mergeStateStatus": "BLOCKED"})
        self.assertIn("CHECK_WORKFLOW", report["actions"])
        self.assertIn("DRAFT", report["actions"])
        self.assertIn("MERGE_BLOCKED", report["actions"])
        self.assertEqual(report["ci"], "UNKNOWN")
        self.assertEqual(report["workflow_actions"], [{"url": RUN, "attempt": 1}])
        self.assertIn(RUN, cli.brief_line(report))
        self.assertIn("0 jobs", cli.brief_line(report))
        self.assertNotIn("approve", cli.brief_line(report).lower())

    def test_queue_exposes_workflow_alongside_review_feedback(self):
        draft = attach(pull(9, state=None, isDraft=True), suite())
        feedback = attach(pull(8, state=None, reviewDecision="CHANGES_REQUESTED"), suite(24))
        empty = attach(pull(7, state=None))
        with patch.object(cli, "graphql", return_value=queue(draft, feedback, empty)):
            code, data = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        a, b, c = data["items"]
        self.assertEqual(a["next_actor"], "maintainer")
        self.assertIn("workflow", a["next_step"].lower())
        self.assertEqual(b["next_step"], "Check review feedback")
        self.assertIn("CHECK_WORKFLOW", b["actions"])
        self.assertEqual(c["next_step"], "Verify CI coverage")
        self.assertEqual(data["counts"]["UNKNOWN"], 3)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.render_queue(data)
        self.assertIn(RUN, output.getvalue())
        self.assertIn(RUN[:-2] + "24", output.getvalue())

    def test_review_context_does_not_hide_an_action_required_run(self):
        signals = dict(reviewDecision="CHANGES_REQUESTED", latestReviews=reviews("b" * 40))
        r = self.brief(suite(), signals=signals)
        self.assertEqual(r["actions"], ["CHECK_WORKFLOW", "ADDRESS_CHANGES"])
        data = attach(pull(7, state=None, **signals), suite())
        with patch.object(cli, "graphql", return_value=queue(data)):
            code, report = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        self.assertEqual(report["items"][0]["change_request_commits"], ["b" * 40])
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            cli.render_queue(report)
        self.assertIn("bbbbbbb", text.getvalue())
        self.assertIn(RUN, text.getvalue())

    def test_missing_or_unrelated_signals_do_not_imply_a_gate(self):
        other = {"totalCount": 1, "nodes": [{"url": URL[:-1] + "8"}]}
        for case in ([], [suite(event="push")], [suite(workflowRun=None)],
                     [suite(status="IN_PROGRESS")], [suite(conclusion="SUCCESS")],
                     [suite(checkRuns={"totalCount": 1})], [suite(matchingPullRequests=other)]):
            with self.subTest(case=case):
                r = self.brief(*case)
                self.assertEqual(r["workflow_actions"], [])
                self.assertEqual(r["actions"], ["VERIFY_CI"])
                self.assertNotIn("Maintainer", cli.brief_line(r))

    def test_only_latest_run_and_attempt_per_workflow_matter(self):
        for newer in [suite(24, number=3, conclusion="SUCCESS"),
                      suite(attempt=2, status="QUEUED", conclusion=None)]:
            for cases in [(newer, suite()), (suite(), newer)]:
                self.assertEqual(self.brief(*cases)["workflow_actions"], [])
        match = {"totalCount": 1, "nodes": [{"url": URL}]}
        r = self.brief(suite(24, workflow="docs"), suite(matchingPullRequests=match))
        self.assertEqual(len(r["workflow_actions"]), 2)
        self.assertIn("(+1 more)", cli.brief_line(r))

    def test_closed_and_active_ci_and_ci_only_commands_keep_their_contract(self):
        closed = self.brief(suite(), signals={"state": "CLOSED"})
        self.assertEqual(closed["actions"], ["CLOSED"])
        data = response(job())
        attach(data["repository"]["pullRequest"], suite())
        with patch.object(cli, "graphql", return_value=data):
            self.assertEqual(invoke(REF)[0], 0)
            self.assertEqual(invoke("pr", REF)[0], 0)
        for query in (cli.QUERY, cli.PINS_QUERY):
            self.assertNotIn("checkSuites", query)
        for query in (cli.BRIEF_QUERY, cli.QUEUE_QUERY):
            self.assertIn("checkSuites(first: 10)", query)
            self.assertNotIn("mutation", query)

    def test_incomplete_suite_page_cannot_promote_a_stale_run(self):
        report = self.brief(*(suite(i + 1, i + 1) for i in range(10)), total=11)
        self.assertIsNone(report["workflow_actions"])
        self.assertEqual(report["actions"], ["VERIFY_CI"])
        self.assertIn("workflow", cli.brief_line(report))
        self.assertTrue(cli.report_diff(report, report)["limited"])

    def test_malformed_counts_and_links_fail_closed(self):
        link = suite()
        link["workflowRun"]["url"] = "https://github.com/other/org/actions/runs/1?secret"
        for bad in [link, suite(attempt=True), suite(checkRuns={"totalCount": False})]:
            data = response(state=None)
            attach(data["repository"]["pullRequest"], bad)
            with patch.object(cli, "graphql", return_value=data):
                code, error = invoke(REF)
            self.assertEqual(code, 1)
            self.assertNotIn("secret", str(error))

    def test_diff_reports_changed_attempts_without_replaying_arbitrary_urls(self):
        first, second = self.brief(suite()), self.brief(suite(attempt=2))
        result = cli.report_diff(first, second)
        delta = result["changes"][0]["fields"]["workflow_actions"]
        self.assertEqual(delta, {"before": [[23, 1]], "after": [[23, 2]]})
        self.assertNotIn(RUN, str(result))
        older = dict(first)
        del older["workflow_actions"]
        self.assertTrue(cli.report_diff(older, first)["limited"])
        for unsafe in (RUN + "?secret", RUN + "/job/1", RUN.replace("widgets", "other")):
            second["workflow_actions"][0]["url"] = unsafe
            with self.assertRaises(cli.Problem) as raised:
                cli.report_diff(first, second)
            self.assertEqual(raised.exception.report["error"], "INVALID_REPORT")

    def test_an_ambiguous_attempt_cannot_route_the_pr(self):
        r = self.brief(suite(), suite(24, conclusion="SUCCESS"))
        self.assertIsNone(r["workflow_actions"])
        self.assertNotIn("CHECK_WORKFLOW", r["actions"])

    def test_empty_panel_and_unavailable_evidence_are_distinct(self):
        refs = {"totalCount": 2, "nodes": [{"url": URL}]}
        pr = attach(pull(7, state=None), suite(matchingPullRequests=refs))
        with patch.object(cli, "graphql", return_value=queue(pr)):
            code, report = invoke("repo", "example/widgets")
        self.assertEqual(code, 2)
        self.assertEqual(report["items"][0]["partial"], ["workflows"])
        self.assertTrue(cli.report_diff(report, report)["limited"])
        self.assertEqual(self.brief()["workflow_actions"], [])

    def test_diff_detects_a_new_gate_even_when_the_ci_verdict_is_unchanged(self):
        old, new = self.brief(), self.brief(suite())
        result = cli.report_diff(old, new)
        self.assertEqual(result["changes"][0]["fields"],
                         {"workflow_actions": {"before": [], "after": [[23, 1]]}})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.render_diff(result)
        self.assertIn("run 23 attempt 1", out.getvalue())
