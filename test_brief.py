"""One-line PR triage, with no live GitHub calls."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import pr_checks as cli
from test_checks import JOB_URL, SHA, URL, invoke, job, page

REF = "example/widgets#7"


def response(*nodes, meta=None, **kwargs):
    result = page(*nodes, **kwargs)
    fields = dict(baseRefName="main", baseRefOid="b" * 40, baseRef={"target": {"oid": "b" * 40}},
                  state="OPEN", isDraft=False,
                  mergeable="MERGEABLE", reviewDecision="APPROVED", mergeStateStatus="CLEAN",
                  reviewRequests={"totalCount": 0}, reviewThreads=threads())
    fields.update(meta or {})
    result["repository"]["pullRequest"].update(fields)
    return result


def threads(*resolved, more=False):
    return dict(totalCount=len(resolved) + int(more), pageInfo={"hasNextPage": more},
                nodes=[dict(id=str(i), isResolved=flag, isOutdated=False) for i, flag in enumerate(resolved)])


def reviews(*commits):
    return dict(totalCount=len(commits), nodes=[
        dict(state="CHANGES_REQUESTED", commit={"oid": oid} if oid else None)
        for oid in commits])


class BriefTests(unittest.TestCase):
    def test_link_follows_the_selected_job_across_pages_with_duplicate_names(self):
        cancel = dict(job("test", "CANCELLED", "a"), detailsUrl=JOB_URL + "6")
        failure = job("test", "FAILURE", "b")
        code, data = self.brief(response(cancel, total=2, after="next", state="FAILURE"),
                                response(failure, total=2, state="FAILURE"))
        self.assertEqual((code, data["counts"]["FAIL"], len(self.calls)), (2, 2, 2))
        self.assertEqual(data.get("first_failure_url"), JOB_URL)
        self.assertEqual(data["cancelled"], 1)
        line = cli.brief_line(data)
        self.assertIn("1 failed, 1 cancelled", line)
        self.assertIn("Check test · " + JOB_URL, line)
        self.assertNotIn(cancel["detailsUrl"], line)

    def test_unavailable_failure_link_never_borrows_another_jobs_link(self):
        for url in (None, JOB_URL.rsplit("/job/", 1)[0], JOB_URL + "?secret",
                    JOB_URL.replace("widgets", "other"), JOB_URL + "#secret",
                    "https://example.org/secret", JOB_URL.replace("/45", "/0")):
            with self.subTest(url=url):
                first = dict(job("test", "FAILURE", "a"), detailsUrl=url)
                code, data = self.brief(response(first, job("test", "FAILURE", "b"), state="FAILURE"))
                self.assertEqual((code, data["first_failure"]), (2, "test"))
                self.assertIsNone(data["first_failure_url"])
                self.assertIn("2 failed", cli.brief_line(data))
                self.assertNotIn("https://", cli.brief_line(data))
                self.assertNotIn("secret", json.dumps(data))

    def test_cancellation_only_and_no_failed_job(self):
        code, data = self.brief(response(job("lint", "CANCELLED"), state="FAILURE"))
        self.assertEqual((code, data["ci"], data["first_failure"]), (2, "FAIL", "lint"))
        self.assertIn("1 cancelled", cli.brief_line(data))
        self.assertNotIn("1 failed", cli.brief_line(data))
        self.assertIn(JOB_URL, cli.brief_line(data))
        for state in ("SUCCESS", "FAILURE"):
            with self.subTest(state=state):
                _, data = self.brief(response(job(), state=state))
                self.assertIsNone(data["first_failure_url"])
                self.assertEqual(data["cancelled"], 0)
                self.assertNotIn(JOB_URL, cli.brief_line(data))

    def test_status_context_cannot_supply_an_actions_job_link(self):
        classic = dict(__typename="StatusContext", id="s", context="lint",
                       state="ERROR", targetUrl=JOB_URL)
        code, data = self.brief(response(classic, state="FAILURE"))
        self.assertEqual((code, data["first_failure"]), (2, "lint"))
        self.assertIsNone(data["first_failure_url"])
        self.assertNotIn(JOB_URL, cli.brief_line(data))

    def test_long_matrix_name_keeps_variant_and_legacy_check_link(self):
        name = "Integration tests on Ubuntu / Python 3.12 / postgres"
        link = "https://github.com/Example/Widgets/runs/123"
        failed = dict(job(name, "FAILURE"), detailsUrl=link)
        code, data = self.brief(response(failed, state="FAILURE"))
        self.assertEqual((code, data["first_failure"], data["first_failure_url"]), (2, name, link))
        self.assertIn("postgres · " + link, cli.brief_line(data))
        _, closed = self.brief(response(failed, state="FAILURE", meta={"state": "CLOSED"}))
        self.assertNotIn(link, cli.brief_line(closed))

    def test_reported_base_is_distinct_from_live_target(self):
        meta = dict(baseRef={"target": {"oid": "c"*40}}, mergeable="CONFLICTING",
                    mergeStateStatus="DIRTY")
        code, report = self.brief(response(job(), meta=meta))
        self.assertEqual((code, report["ci"], report["base_sha"]), (2, "PASS", "b"*40))
        self.assertEqual(report["target_sha"], "c"*40)
        self.assertEqual(report["actions"], ["RESOLVE_CONFLICT"])
        self.assertIn("base bbbbbbb", cli.brief_line(report))
        self.assertIn("main now ccccccc", cli.brief_line(report))
        self.assertNotIn("behind", cli.brief_line(report))
        # A different SHA alone does not establish a conflict or a behind count.
        code, report = self.brief(response(job(), meta={"baseRef": meta["baseRef"]}))
        self.assertEqual((code, report["actions"]), (0, []))

    def test_unavailable_or_moving_target_is_never_silently_reused(self):
        code, r = self.brief(response(job(), meta=dict(baseRef=None)))
        self.assertEqual((code, r["target_sha"], r["actions"]), (2, None, ["VERIFY_BASE"]))
        self.assertIn("target", cli.brief_line(r))
        code, r = self.brief(response(job(), total=2, after="x"),
                             response(job(uid="2"), total=2, meta=dict(baseRef={"target":{"oid":"e"*40}})))
        self.assertEqual((code, r["error"]), (1, "INCOMPLETE"))
        self.assertNotIn("actions", r)

    def brief(self, *pages, args=(REF,)):
        with patch.object(cli, "graphql", side_effect=pages) as api:
            status, data = invoke(*args)
        self.calls = api.call_args_list
        return status, data

    def test_conflicting_and_review_required_despite_green_ci(self):
        data = response(job(), meta=dict(mergeable="CONFLICTING", reviewDecision="REVIEW_REQUIRED"))
        code, r = self.brief(data, args=(URL, "--sha", SHA))
        self.assertEqual((code, r["head"], r["ci"]), (2, SHA, "PASS"))
        self.assertEqual(r["actions"], ["RESOLVE_CONFLICT", "GET_REVIEW"])
        self.assertEqual(len(self.calls), 1)
        query = self.calls[0].args[0]
        self.assertTrue(all(name in query for name in ["mergeable", "reviewDecision", "baseRefOid"]))
        self.assertNotIn("mutation", query.lower())
        with patch.object(cli, "graphql", return_value=data):
            self.assertEqual(invoke("pr", REF)[0], 0)  # Legacy CI-only contract.
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main([REF]), 2)
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        for bit in (REF, SHA[:7], "1/1", "conflict", "review"):
            self.assertIn(bit, out.getvalue())

    def test_repo_named_pull_and_unsettled_rollup(self):
        data = response(job(), state="PENDING")
        data["repository"]["pullRequest"]["url"] = "https://github.com/example/pull/pull/7"
        with patch.object(cli, "graphql", return_value=data):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["example/pull#7"]), 2)
        self.assertTrue(out.getvalue().startswith("example/pull#7 @aaaaaaa"))
        self.assertIn("rollup pending", out.getvalue())
        self.assertIn("Wait for CI", out.getvalue())

    def test_stable_pages_keep_a_late_failure(self):
        code, r = self.brief(response(job(), total=2, after="next", state="FAILURE"),
                             response(job("end-to-end", "FAILURE", "two"), total=2, state="FAILURE"))
        self.assertEqual((code, r["actions"], r["first_failure"]), (2, ["CHECK_FAILURE"], "end-to-end"))
        self.assertEqual((len(self.calls), self.calls[1].args[1]["cursor"]), (2, "next"))

    def test_no_reported_blockers_does_not_claim_merge_ready(self):
        code, r = self.brief(response(job()))
        self.assertEqual((code, r["actions"], r["ci"]), (0, [], "PASS"))
        self.assertNotIn("ready", json.dumps(r).lower())

    def test_green_approved_and_blocked_is_distinct_from_clean(self):
        # Same review and conflict status, different GitHub merge state.
        blocked = response(job(), meta=dict(mergeStateStatus="BLOCKED"))
        code, report = self.brief(blocked)
        self.assertEqual((code, report["actions"]), (2, ["MERGE_BLOCKED"]))
        self.assertEqual((report["merge_state"], report["ci"]), ("BLOCKED", "PASS"))
        self.assertIn("blocked", cli.brief_line(report))
        query = self.calls[0].args[0]
        for key in ("mergeStateStatus", "reviewThreads", "reviewRequests", "isResolved"):
            self.assertIn(key, query)
        with patch.object(cli, "graphql", return_value=blocked):
            self.assertEqual(invoke("pr", REF)[0], 0)
        self.assertNotIn("reviewThreads", cli.QUERY)

    def test_current_thread_precedes_an_outdated_link_without_hiding_it(self):
        review = threads(False, False, True)
        links = [URL + "#discussion_r" + str(i) for i in (1, 2, 3)]
        for i, node in enumerate(review["nodes"]):
            node.update(isOutdated=i != 1, comments={"nodes": [{"url": links[i]}]})
        code, report = self.brief(response(job(), meta={"reviewThreads": review}))
        self.assertEqual((code, report["unresolved_threads"]), (2, 2))
        self.assertIn(links[1], cli.brief_line(report))
        self.assertNotIn(links[0], cli.brief_line(report))
        self.assertEqual(report["outdated_thread_ids"], ["0"])
        self.assertEqual(report["unresolved_thread_urls"]["0"], links[0])
        self.assertIn("1 outdated", cli.brief_line(report))
        self.assertIn("isOutdated", self.calls[0].args[0])

    def test_outdated_thread_still_needs_review_even_without_a_link(self):
        review = threads(False)
        review["nodes"][0]["isOutdated"] = True
        code, report = self.brief(response(job(), meta={"reviewThreads": review}))
        self.assertEqual((code, report["actions"]), (2, ["CHECK_THREADS"]))
        self.assertIn("1 outdated", cli.brief_line(report))

    def test_outdated_status_is_pinned_across_pages(self):
        review = threads(False)
        first = response(job(), total=2, after="more", meta={"reviewThreads": review})
        changed = threads(False)
        changed["nodes"][0]["isOutdated"] = True
        second = response(job(uid="two"), total=2, meta={"reviewThreads": changed})
        code, result = self.brief(first, second)
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "INCOMPLETE")
        review["nodes"][0]["isOutdated"] = 1
        self.assertEqual(self.brief(response(job(), meta={"reviewThreads": review}))[0], 1)

    def test_summary_links_only_to_open_threads_on_this_pr(self):
        review = threads(True, False, False)
        links = [URL + "#discussion_r" + str(n) for n in (11, 22, 33)]
        for node, link in zip(review["nodes"], links):
            node["comments"] = {"nodes": [{"url": link}]}
        review["nodes"].reverse()
        code, report = self.brief(response(job(), meta={"reviewThreads": review}))
        self.assertEqual((code, report["ci"], report["actions"]), (2, "PASS", ["CHECK_THREADS"]))
        self.assertEqual(report.get("unresolved_thread_urls"), {"1": links[1], "2": links[2]})
        self.assertNotIn(links[0], json.dumps(report))
        line = cli.brief_line(report)
        self.assertIn("Check 2 unresolved threads", line)
        self.assertIn(links[1], line)
        self.assertNotIn(links[2], line)
        self.assertEqual(len(self.calls), 1)
        self.assertRegex(self.calls[0].args[0], r"comments\(first:\s*1\)\s*\{\s*nodes\s*\{\s*url\s*\}\s*\}")
        self.assertNotIn("comments(", cli.QUERY)
        self.assertNotIn("comments(", cli.PINS_QUERY)

    def test_missing_or_untrusted_thread_link_keeps_review_signal(self):
        for url in (None, "", "https://other.example/#discussion_r1",
                    URL + "0#discussion_r12", URL + "#discussion_r0",
                    URL + "#discussion_r1?secret=yes", URL + "#discussion_r1\n"):
            with self.subTest(url=url):
                review = threads(False)
                review["nodes"][0]["comments"] = {"nodes": [] if url is None else [{"url": url}]}
                code, report = self.brief(response(job(), meta={"reviewThreads": review}))
                self.assertEqual((code, report["unresolved_threads"]), (2, 1))
                self.assertEqual(report["unresolved_thread_urls"], {})
                self.assertIn("Check 1 unresolved thread", cli.brief_line(report))
                self.assertNotIn("#discussion", json.dumps(report))
                self.assertNotIn("secret", cli.brief_line(report))

    def test_moved_thread_link_between_check_pages_refuses_mixed_summary(self):
        def linked(n):
            review = threads(False)
            review["nodes"][0]["comments"] = {"nodes": [{"url": URL + "#discussion_r" + str(n)}]}
            return dict(reviewThreads=review)

        first = response(job(), total=2, after="next", meta=linked(3))
        code, result = self.brief(first, response(job(uid="other"), total=2, meta=linked(4)))
        self.assertEqual((code, result.get("error")), (1, "INCOMPLETE"))

    def test_reordering_threads_does_not_change_the_selected_link(self):
        review = threads(False, False)
        for node in review["nodes"]:
            node["comments"] = {"nodes": [{"url": URL + "#discussion_r1" + node["id"]}]}
        reverse = dict(review, nodes=review["nodes"][::-1])
        first = response(job(), total=2, after="next", meta={"reviewThreads": reverse})
        second = response(job(uid="other"), total=2, meta={"reviewThreads": review})
        code, report = self.brief(first, second)
        self.assertEqual(code, 2)
        self.assertIn(URL + "#discussion_r10", cli.brief_line(report))
        self.assertEqual(len(report["unresolved_thread_urls"]), 2)

    def test_unresolved_threads_are_independent_of_merge_block(self):
        for state in ("CLEAN", "BLOCKED"):
            with self.subTest(state=state):
                code, report = self.brief(response(job(), meta=dict(
                    mergeStateStatus=state, reviewThreads=threads(False, True, False))))
                self.assertEqual((code, report["unresolved_threads"]), (2, 2))
                self.assertIn("CHECK_THREADS", report["actions"])
                self.assertIn("2 unresolved", cli.brief_line(report))
                self.assertEqual("MERGE_BLOCKED" in report["actions"], state == "BLOCKED")

    def test_requested_review_does_not_prompt_another_request(self):
        code, report = self.brief(response(job(), meta=dict(
            reviewDecision="REVIEW_REQUIRED", reviewRequests={"totalCount": 1},
            mergeable="CONFLICTING", mergeStateStatus="DIRTY")))
        self.assertEqual((code, report["actions"]), (2, ["RESOLVE_CONFLICT", "REVIEW_REQUESTED"]))
        self.assertIn("already requested", cli.brief_line(report))
        self.assertEqual(report["review_requests"], 1)

    def test_partial_or_invalid_threads_never_pass(self):
        code, report = self.brief(response(job(), meta=dict(
            reviewThreads=threads(*([True] * 100), more=True))))
        self.assertEqual((code, report["actions"]), (2, ["VERIFY_THREADS"]))
        self.assertIsNone(report["unresolved_threads"])
        self.assertIsNone(report["unresolved_thread_ids"])
        self.assertIsNone(report["unresolved_thread_urls"])
        self.assertIsNone(report["outdated_thread_ids"])
        duplicate = threads(True, True)
        duplicate["nodes"][1]["id"] = "0"
        for meta in [dict(reviewThreads=threads(1)), dict(reviewThreads=duplicate),
                     dict(reviewThreads=dict(threads(True), totalCount=2)),
                     dict(reviewRequests={"totalCount": False}), dict(mergeStateStatus=None)]:
            with self.subTest(meta=meta):
                self.assertEqual(self.brief(response(job(), meta=meta))[0], 1)

    def test_other_merge_states_need_verification(self):
        for state in ["BEHIND", "HAS_HOOKS", "UNSTABLE", "UNKNOWN", "FUTURE_STATE"]:
            code, report = self.brief(response(job(), meta={"mergeStateStatus": state}))
            self.assertEqual(code, 2)
            self.assertIn("CHECK_BASE" if state == "BEHIND" else "VERIFY_MERGE_STATE",
                          report["actions"])

    def test_review_signals_cannot_change_between_pages(self):
        for changes in [dict(mergeStateStatus="BLOCKED"), dict(reviewRequests={"totalCount": 1}),
                        dict(reviewThreads=threads(False))]:
            code, r = self.brief(response(job(), total=2, after="x"),
                                 response(job(uid="next"), total=2, meta=changes))
            self.assertEqual((code, r["error"]), (1, "INCOMPLETE"))

    def test_paginated_checks_reject_replaced_threads_but_allow_reordering(self):
        first = threads(False, True, False)
        page1 = response(job(), total=2, after="x", meta={"reviewThreads": first})
        page2 = response(job(uid="next"), total=2, meta={"reviewThreads": threads(True, False, False)})
        code, result = self.brief(page1, page2)
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "INCOMPLETE")
        reordered = dict(first, nodes=first["nodes"][::-1])
        code, result = self.brief(page1, response(job(uid="next"), total=2, meta={"reviewThreads": reordered}))
        self.assertEqual(code, 2)
        self.assertEqual(result["unresolved_thread_ids"], ["0", "2"])
        self.assertEqual(len(self.calls), 2)

    def test_request_precedes_unknown_ci_without_hiding_threads(self):
        meta = dict(reviewDecision="CHANGES_REQUESTED", reviewThreads=threads(False, False),
                    mergeStateStatus="BEHIND", latestReviews=reviews("e" * 40))
        code, report = self.brief(response(state=None, meta=meta))
        self.assertEqual((code, report["ci"]), (2, "UNKNOWN"))
        self.assertEqual(report["actions"], [
            "ADDRESS_CHANGES", "VERIFY_CI", "CHECK_THREADS", "CHECK_BASE"])
        self.assertEqual(report["change_request_commits"], ["e" * 40])
        line = cli.brief_line(report)
        self.assertIn("Compare requested changes on eeeeeee with this head", line)
        self.assertIn("Verify incomplete checks", line)
        self.assertEqual(len(self.calls), 1)

    def test_request_distinguishes_the_current_head_and_mixed_revisions(self):
        for commits, label in [([SHA], "requested changes on this head"),
                               ([SHA, "c" * 40, SHA], "requested changes on 2 commits"),
                               ([SHA[:7] + "b" * 33], "aaaaaaab")]:
            with self.subTest(commits=commits):
                meta = dict(reviewDecision="CHANGES_REQUESTED", latestReviews=reviews(*commits))
                code, report = self.brief(response(job(), meta=meta))
                self.assertEqual((code, report["actions"]), (2, ["ADDRESS_CHANGES"]))
                self.assertEqual(report["change_request_commits"], sorted(set(commits)))
                self.assertIn(label, cli.brief_line(report))
        with patch.object(cli, "graphql", return_value=response(job(), meta=meta)):
            self.assertEqual(invoke("pr", REF)[0], 0)
        self.assertNotIn("latestReviews", cli.QUERY)
        self.assertNotIn("latestReviews", cli.PINS_QUERY)

    def test_missing_review_evidence_keeps_the_request_open(self):
        other = reviews(SHA)
        other["nodes"][0]["state"] = "APPROVED"
        partial = dict(reviews(*([SHA] * 10)), totalCount=11)
        for data in [None, reviews(), reviews(None), reviews(SHA, None), other, partial]:
            with self.subTest(data=data):
                meta = dict(reviewDecision="CHANGES_REQUESTED", latestReviews=data)
                code, report = self.brief(response(job(), meta=meta))
                self.assertEqual((code, report["actions"]), (2, ["ADDRESS_CHANGES"]))
                self.assertIsNone(report["change_request_commits"])
                self.assertIn("Check requested changes against this head", cli.brief_line(report))
                self.assertTrue(cli.report_diff(report, report)["limited"])

    def test_request_commit_and_context_must_be_consistent(self):
        def page_with(oid, uid="a", **kwargs):
            meta = dict(reviewDecision="CHANGES_REQUESTED", latestReviews=reviews(oid))
            return response(job(uid=uid), meta=meta, **kwargs)
        code, error = self.brief(page_with("e" * 40, total=2, after="next"),
                                 page_with(SHA, "b", total=2))
        self.assertEqual((code, error["error"]), (1, "INCOMPLETE"))
        code, error = self.brief(page_with("untrusted\\nvalue"))
        self.assertEqual((code, error["error"]), (1, "INCOMPLETE"))
        self.assertNotIn("untrusted", str(error))

    def test_request_does_not_displace_conflict_or_failed_job(self):
        meta = dict(reviewDecision="CHANGES_REQUESTED", mergeStateStatus="DIRTY",
                    mergeable="CONFLICTING", latestReviews=reviews(SHA))
        code, report = self.brief(response(job("unit", "FAILURE"), state="FAILURE", meta=meta))
        self.assertEqual((code, report["actions"]),
                         (2, ["RESOLVE_CONFLICT", "CHECK_FAILURE", "ADDRESS_CHANGES"]))

    def test_historical_changes_do_not_override_current_review_or_closure(self):
        for state, decision, expected in [("MERGED", "CHANGES_REQUESTED", ["MERGED"]),
                                          ("CLOSED", "CHANGES_REQUESTED", ["CLOSED"]),
                                          ("OPEN", "APPROVED", [])]:
            with self.subTest(state=state):
                meta = dict(state=state, reviewDecision=decision, latestReviews=reviews("e" * 40))
                code, report = self.brief(response(job(), meta=meta))
                self.assertEqual(code, 2 if expected else 0)
                self.assertEqual(report["actions"], expected)
                self.assertEqual(report["change_request_commits"], [])
                self.assertNotIn("eeeeeee", cli.brief_line(report))

    def test_request_diff_preserves_evidence_and_accepts_previous_reports(self):
        def summary(oid):
            meta = dict(reviewDecision="CHANGES_REQUESTED", latestReviews=reviews(oid))
            return self.brief(response(job(), meta=meta))[1]
        old, new = summary("e" * 40), summary(SHA)
        diff = cli.report_diff(old, new)
        field = diff["changes"][0]["fields"]["change_request_commits"]
        self.assertEqual(field, dict(before=["e" * 40], after=[SHA]))
        self.assertIn("eeeeeee", cli.format_change("change_request_commits", field))
        del old["change_request_commits"]
        self.assertTrue(cli.report_diff(old, new)["limited"])
        for invalid in [[], [SHA, SHA], ["invalid"], ["a" * 40] * 11, "bad"]:
            with self.subTest(invalid=invalid), self.assertRaises(cli.Problem):
                cli.report_diff(dict(old, change_request_commits=invalid), new)

    def test_actionable_and_uncertain_results(self):
        for meta, action in [
            ({"reviewDecision": None}, "VERIFY_REVIEWS"),
            ({"reviewDecision": "CHANGES_REQUESTED"}, "ADDRESS_CHANGES"),
            ({"mergeable":"UNKNOWN"}, "VERIFY_CONFLICTS"),
            ({"isDraft":True}, "DRAFT"),
            ({"state":"CLOSED"}, "CLOSED"),
            ({"state":"MERGED"}, "MERGED"),
        ]:
            with self.subTest(meta=meta):
                code, r = self.brief(response(job(), meta=meta))
                self.assertEqual((code, r["actions"]), (2, [action]))

    def test_pending_fail_skipped_and_empty(self):
        for nodes, rollup, expected in [
            ([job("unit", "FAILURE")], "FAILURE", "CHECK_FAILURE"),
            ([job(status="QUEUED", result=None)], "PENDING", "WAIT_CI"),
            ([job(result="SKIPPED")], "SUCCESS", "VERIFY_CI"),
            ([], None, "VERIFY_CI"),
            ([job()], "PENDING", "WAIT_CI"),
        ]:
            with self.subTest(rollup=rollup):
                code, r = self.brief(response(*nodes, state=rollup))
                self.assertEqual((code, r["actions"]), (2, [expected]))
                if expected == "CHECK_FAILURE":
                    self.assertEqual(r["first_failure"], "unit")

    def test_changed_branch_review_or_head_cannot_be_mixed(self):
        for changes in [dict(baseRefOid="e"*40), dict(baseRefName="dev"),
                        dict(mergeable="UNKNOWN"), dict(reviewDecision=None), dict(isDraft=True)]:
            with self.subTest(changes=changes):
                code, r = self.brief(response(job(), total=2, after="x"),
                                     response(job(uid="next"), total=2, meta=changes))
                self.assertEqual((code, r["error"]), (1, "INCOMPLETE"))
                self.assertNotIn("actions", r)
        code, r = self.brief(response(job()), args=(REF, "--sha", "b"*7))
        self.assertEqual((code, r["error"]), (3, "HEAD_MOVED"))
        self.assertEqual(len(self.calls), 1)

    def test_incomplete_fields_never_leak_raw_input_or_pass(self):
        for changes in [dict(isDraft=0), dict(mergeable="MAYBE"), dict(baseRefOid=None),
                        dict(reviewDecision="NEW_VALUE"), dict(baseRefName="main\nsecret")]:
            code, r = self.brief(response(job(),meta=changes))
            self.assertEqual(code, 1)
            self.assertNotIn("secret", json.dumps(r))
        data=response(job())
        del data["repository"]["pullRequest"]["reviewDecision"]
        self.assertEqual(self.brief(data)[0], 1)

    def test_offline_demo_json_and_validation_before_io(self):
        with patch.object(cli, "graphql", side_effect=AssertionError):
            code, r = invoke("--demo")
            self.assertEqual((code,r["ci"],r["demo"]), (2,"PASS",True))
            self.assertIn("RESOLVE_CONFLICT", r["actions"])
            for args in [(REF, "--demo"), (REF, "--sha", "???"), ("https://github.com.evil/example/widgets/pull/7",)]:
                self.assertEqual(invoke(*args)[0], 1)

    def test_machine_format_after_target_and_long_failure_name(self):
        data = response(job("unit" * 200, "FAILURE"), state="FAILURE")
        with patch.object(cli, "graphql", return_value=data):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main([REF,"--json"]),2)
            self.assertEqual(json.loads(out.getvalue())["first_failure"],"unit"*200)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main([REF]),2)
            self.assertIn("unit", out.getvalue())
            self.assertLess(len(out.getvalue()),160)


if __name__ == "__main__":
    unittest.main()
