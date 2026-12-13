"""Read-only GitHub PR and repository triage. Python 3.9+, standard library."""
import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict

VERSION = "0.4.0"
PROGRAM = "oss-triage-checks" if os.path.basename(sys.argv[0]) == "oss-triage-checks" else "oss-triage"
MAX_PAGES = 10
QUERY = """query PRChecks($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      url
      headRefOid
      commits(last: 1) {
        nodes {
          commit {
            oid
            statusCheckRollup {
              state
              contexts(first: 100, after: $cursor) {
                totalCount
                pageInfo { hasNextPage endCursor }
                nodes {
                  __typename
                  ... on CheckRun { id name status conclusion detailsUrl }
                  ... on StatusContext { id context state targetUrl }
                }
              }
            }
          }
        }
      }
    }
  }
}"""
BASE_FIELDS = "headRefOid baseRefName baseRefOid baseRef { target { oid } }"
BRIEF_FIELDS = BASE_FIELDS + """ state isDraft
      mergeable mergeStateStatus reviewDecision
      reviewRequests(first: 1) { totalCount }
      reviewThreads(first: 100) {
        totalCount
        pageInfo { hasNextPage }
        nodes { id isResolved }
      }"""
BRIEF_QUERY = QUERY.replace("headRefOid", BRIEF_FIELDS, 1)
QUEUE_PAGE = 8
QUEUE_QUERY = """query OpenPRs($owner: String!, $repo: String!, $size: Int!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    nameWithOwner
    pullRequests(states: OPEN, first: $size, after: $cursor,
                 orderBy: {field: CREATED_AT, direction: DESC}) {
      totalCount pageInfo { hasNextPage endCursor }
      nodes { number url FIELDS }
    }
  }
}"""
PINS_QUERY = QUEUE_QUERY.replace("FIELDS", BASE_FIELDS)
QUEUE_QUERY = QUEUE_QUERY.replace("FIELDS", BRIEF_FIELDS + """
    title
    closingIssuesReferences(first: 10) { totalCount nodes { url } }
    commits(last: 1) { nodes { commit { oid statusCheckRollup {
      state contexts(first: 100) {
        totalCount pageInfo { hasNextPage }
        nodes {
          __typename
          ... on CheckRun { id name status conclusion detailsUrl }
          ... on StatusContext { id context state targetUrl }
        }
      }
    } } } }
""")
ANNOTATIONS_QUERY = """query Failures($ids: [ID!]!) {
  nodes(ids: $ids) { ... on CheckRun {
    id annotations(first: 3) { totalCount nodes { annotationLevel message } }
  } }
}"""
VIEWER = "query Viewer { viewer { login } }"
REPO = r"([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)"
NUMBER = r"([1-9][0-9]{0,9})"
JOB_URL = re.compile(
    r"https://github\.com/" + REPO + r"/(?:actions/runs/[0-9]+(?:/job/[0-9]+)?|runs/[0-9]+)"
)
IN_FLIGHT = {"IN_PROGRESS", "PENDING", "QUEUED", "REQUESTED", "WAITING", "EXPECTED"}
FAILURES = {"ERROR", "FAILURE", "ACTION_REQUIRED", "CANCELLED",
            "TIMED_OUT", "STARTUP_FAILURE", "STALE"}
ORDER = ("FAIL", "WAIT", "UNKNOWN", "PASS")


class Problem(Exception):
    """Only include messages and metadata safe for terminal and JSON output."""

    def __init__(self, code, message, **details):
        super().__init__(message)
        self.report = dict(error=code, message=message, **details)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem("USAGE", f"Check command arguments with {PROGRAM} --help.")


def printable(value):
    return (isinstance(value, str) and value.strip() and
            all(unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value))


def resolve(target):
    match = (re.fullmatch(r"https://github\.com/" + REPO + "/pull/" + NUMBER
                          + r"(?:/(?:checks|files|commits))?/?", target)
             or re.fullmatch(REPO + "#" + NUMBER, target))
    if not match or match[1].split("/")[1] in (".", "..") or int(match[2]) > 2147483647:
        raise Problem("INVALID_PR", "Use a github.com pull request URL or OWNER/REPO#NUMBER.")
    owner, repo = match[1].split("/")
    return dict(owner=owner, repo=repo, number=int(match[2]))


def graphql(query, variables):
    cmd = ["gh", "api", "graphql", "--hostname", "github.com"]
    if "ids" in variables:
        # Pass a real JSON array. Repeating raw -f fields loses the array type.
        cmd.extend(["--input", "-"])
        request = {"input": json.dumps(dict(query=query, variables=variables)).encode()}
    else:
        request = {"stdin": subprocess.DEVNULL}
        cmd.extend(["-f", "query=" + query])
        for key, value in variables.items():
            cmd.extend(["-F" if key in ("number", "size") else "-f", f"{key}={value}"])
    env = dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1",
               GH_NO_EXTENSION_UPDATE_NOTIFIER="1", GH_PAGER="cat")
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=20, env=env, **request)
    except subprocess.TimeoutExpired:
        raise Problem("TIMEOUT", "GitHub request timed out.") from None
    except OSError:
        raise Problem("GH_UNAVAILABLE", "Check that gh is available on PATH.") from None
    if proc.returncode:
        raise Problem("GH_FAILED", "Check gh auth status, network access and repository permissions.")
    try:
        body = json.loads(proc.stdout)
    except (ValueError, UnicodeError):
        raise Problem("INVALID_RESPONSE", "Expected JSON from GitHub.") from None
    if not isinstance(body, dict) or body.get("errors") or not isinstance(body.get("data"), dict):
        raise Problem("API_ERROR", "GitHub returned incomplete data or an API error.")
    return body["data"]


def doctor(demo):
    info = dict(version=VERSION, python=sys.version.split()[0], demo=demo)
    if demo:
        return dict(info, auth="not_required", fixture="built-in", endpoint="offline")
    source = "env" if os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN") else "gh"
    try:
        login = graphql(VIEWER, {})["viewer"]["login"]
        if not printable(login):
            raise Problem("NO_VIEWER", "Check gh auth status.")
    except Problem as exc:
        exc.report.update(info, auth=source, authenticated=None)
        raise
    return dict(info, auth=source, authenticated=True, login=login, endpoint="github.com")


def validate(condition):
    if not condition:
        raise Problem("INCOMPLETE", "Check data changed or was incomplete. No verdict issued.")


def unresolved_count(connection):
    """Keep the read bounded. A partial thread list cannot prove zero unresolved."""
    total, nodes = connection["totalCount"], connection["nodes"]
    more = connection["pageInfo"]["hasNextPage"]
    validate(type(total) is int and total >= 0 and type(more) is bool)
    validate(isinstance(nodes, list) and len(nodes) <= 100 and len(nodes) <= total)
    validate(more == (len(nodes) < total))
    validate(all(printable(n["id"]) and type(n["isResolved"]) is bool for n in nodes))
    validate(len({n["id"] for n in nodes}) == len(nodes))
    return None if more else sum(not n["isResolved"] for n in nodes)


def base_info(pr):
    """Keep GitHub's PR base value separate from the live branch tip."""
    base, oid, ref = pr["baseRefName"], pr["baseRefOid"], pr["baseRef"]
    target = None if ref is None else ref["target"]["oid"]
    validate(printable(base) and re.fullmatch("[0-9a-f]{40}", oid))
    validate(ref is None or re.fullmatch("[0-9a-f]{40}", target))
    return dict(base=base, base_sha=oid, target_sha=target)


def pr_context(pr):
    """The context is pinned alongside the head and checked across every page."""
    state, draft = pr["state"], pr["isDraft"]
    merge, review = pr["mergeable"], pr["reviewDecision"]
    merge_state = pr["mergeStateStatus"]
    requested = pr["reviewRequests"]["totalCount"]
    validate(printable(merge_state) and type(requested) is int and requested >= 0)
    validate(state in ("OPEN", "CLOSED", "MERGED") and type(draft) is bool)
    validate(merge in ("MERGEABLE", "CONFLICTING", "UNKNOWN"))
    validate(review in (None, "APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED"))
    return dict(base_info(pr), state=state, draft=draft, mergeable=merge,
                merge_state=merge_state, review=review, review_requests=requested,
                unresolved_threads=unresolved_count(pr["reviewThreads"]))


def brief_report(ci, context):
    """CI and review signals are independent. Neither determines branch rules."""
    actions = []
    if context["state"] != "OPEN":
        actions.append(context["state"])
    else:
        merge = context["mergeable"]
        if merge == "CONFLICTING":
            actions.append("RESOLVE_CONFLICT")
        if context["target_sha"] is None:
            actions.append("VERIFY_BASE")
        if ci["decision"] != "PASS":
            actions.append({"WAIT": "WAIT_CI", "FAIL": "CHECK_FAILURE",
                            "UNKNOWN": "VERIFY_CI"}[ci["decision"]])
        if context["draft"]:
            actions.append("DRAFT")
        if context["unresolved_threads"] is None:
            actions.append("VERIFY_THREADS")
        elif context["unresolved_threads"]:
            actions.append("CHECK_THREADS")
        review = context["review"]
        if review == "CHANGES_REQUESTED":
            actions.append("ADDRESS_CHANGES")
        elif not context["draft"] and review == "REVIEW_REQUIRED":
            actions.append("REVIEW_REQUESTED" if context["review_requests"] else "GET_REVIEW")
        elif not context["draft"] and review is None:
            actions.append("VERIFY_REVIEWS")
        if merge == "UNKNOWN":
            actions.append("VERIFY_CONFLICTS")
        # Conflict detection and GitHub's merge gate are independent. Never
        # attribute a block to a thread or reviewer based on coincidence.
        gate = context["merge_state"]
        if gate == "BLOCKED":
            actions.append("MERGE_BLOCKED")
        elif gate == "BEHIND":
            actions.append("CHECK_BASE")
        elif gate != "CLEAN" and not (
            (gate == "DIRTY" and merge == "CONFLICTING")
            or (gate == "DRAFT" and context["draft"])
            or (gate == "UNKNOWN" and merge == "UNKNOWN")
        ):
            actions.append("VERIFY_MERGE_STATE")
    # Fail-fast can cancel a job that sorts ahead of the one that actually failed.
    failures = [j for j in ci["jobs"] if j["decision"] == "FAIL"]
    failed = next((j["name"] for j in failures if j["result"] != "CANCELLED"),
                  failures[0]["name"] if failures else None)
    results = Counter(j["result"] for j in ci["jobs"])
    return dict(context, url=ci["url"], head=ci["head"], demo=ci["demo"], ci=ci["decision"],
                rollup=ci["rollup"], skipped=results["SKIPPED"], neutral=results["NEUTRAL"],
                counts=ci["counts"], first_failure=failed, actions=actions)


def base_label(data):
    base, target = data["base_sha"], data["target_sha"]
    if target is None or target == base:
        return ""
    # Prefixes must be distinguishable even for two similar SHAs.
    width = next(n for n in range(7, 41) if base[:n] != target[:n])
    return f" | base {base[:width]} · {data['base'][:40]} now {target[:width]}"


def brief_line(data):
    def short(value):
        return value if len(value) <= 40 else value[:39] + "…"

    failure = data["first_failure"]
    threads = data["unresolved_threads"]
    labels = {
        "RESOLVE_CONFLICT": "Resolve conflicts with " + short(data["base"]),
        "CHECK_FAILURE": "Check " + short(failure) if failure else "Inspect failed CI",
        "WAIT_CI": "Wait for CI",
        "VERIFY_CI": "Verify incomplete checks",
        "DRAFT": "Draft PR",
        "GET_REVIEW": "Get a review",
        "REVIEW_REQUESTED": "Review already requested",
        "CHECK_THREADS": f"Check {threads} unresolved thread" + ("" if threads == 1 else "s"),
        "VERIFY_THREADS": "Check remaining review threads on GitHub",
        "MERGE_BLOCKED": "Merge blocked on GitHub",
        "CHECK_BASE": "Check updates on " + short(data["base"]),
        "VERIFY_MERGE_STATE": "Verify merge state on GitHub",
        "VERIFY_BASE": "Verify the missing target branch",
        "VERIFY_REVIEWS": "Verify review status",
        "ADDRESS_CHANGES": "Address requested changes",
        "VERIFY_CONFLICTS": "Recheck merge status",
        "MERGED": "Already merged",
        "CLOSED": "PR closed",
    }
    owner, repo, _, number = data["url"].split("/")[-4:]
    ref = f"{owner}/{repo}#{number}"
    counts = data["counts"]
    total = sum(counts.values())
    jobs = f"{counts['PASS']}/{total} passed" if total else "no checks reported"
    for kind in ("skipped", "neutral"):
        if data[kind]:
            jobs += f", {data[kind]} {kind}"
    if (data["rollup"] == "SUCCESS" and counts["UNKNOWN"] > 0
            and counts["UNKNOWN"] == data["skipped"] + data["neutral"]):
        labels["VERIFY_CI"] = "Check which jobs are required"
    if total and counts["PASS"] == total and data["ci"] != "PASS":
        status = {"FAIL": "failed", "WAIT": "pending", "UNKNOWN": "unknown"}[data["ci"]]
        jobs += f" (rollup {status})"
    steps = " · ".join(labels[key] for key in data["actions"]) or "Verify branch rules on GitHub"
    return f"{ref} @{data['head'][:7]} | CI {jobs} | {steps}{base_label(data)}"


def snapshot(variables, expected, brief=False):
    """Pin every page to the same PR, head, rollup and count. Never mix snapshots."""
    cursor = None
    cursors = set()
    by_id = {}
    expected_url = "https://github.com/{owner}/{repo}/pull/{number}".format(**variables)
    for page in range(MAX_PAGES):
        params = dict(variables, cursor=cursor) if cursor else variables
        pr = graphql(BRIEF_QUERY if brief else QUERY, params)["repository"]["pullRequest"]
        head = pr["headRefOid"]
        validate(pr["url"].lower() == expected_url.lower() and re.fullmatch("[0-9a-f]{40}", head))
        if expected and not head.startswith(expected):
            raise Problem("HEAD_MOVED", "The current head differs from the requested SHA.",
                          head=head, expected=expected, url=pr["url"])
        context = pr_context(pr) if brief else None
        commits = pr["commits"]["nodes"]
        validate(len(commits) == 1 and commits[0]["commit"]["oid"] == head)
        rollup = commits[0]["commit"]["statusCheckRollup"]
        if rollup is None:
            validate(page == 0)
            return (pr["url"], head, None, []), context
        contexts = rollup["contexts"]
        total = contexts["totalCount"]
        validate(type(total) is int and 0 <= total <= MAX_PAGES * 100 and printable(rollup["state"]))
        info = (pr["url"], head, rollup["state"], total, context)
        if page == 0:
            first = info
        validate(first == info)
        nodes = contexts["nodes"]
        validate(isinstance(nodes, list) and len(nodes) <= 100)
        for node in nodes:
            uid = node["id"]
            validate(printable(uid) and uid not in by_id)
            by_id[uid] = node
        paging = contexts["pageInfo"]
        if paging["hasNextPage"] is False:
            validate(len(by_id) == total)
            return (pr["url"], head, rollup["state"], list(by_id.values())), context
        cursor = paging["endCursor"]
        validate(paging["hasNextPage"] is True and nodes and len(by_id) < total and
                 printable(cursor) and cursor not in cursors)
        cursors.add(cursor)
    raise Problem("PAGE_LIMIT", "Exceeded the ten-page limit. No verdict issued.")


def demo_snapshot(brief=False):
    names = ["test (3.9, 1.10, 2)", "test (3.9, 2.0, 1.4)", "test (3.9, 2.0, 2)", "test_success"]
    results = ["SUCCESS", "FAILURE", "CANCELLED", "SKIPPED"]
    nodes = [dict(__typename="CheckRun", id=f"example-{i}", name=name,
                  status="COMPLETED", conclusion=result, detailsUrl=None)
             for i, (name, result) in enumerate(zip(names, results))]
    context = None
    if brief:
        for node in nodes:
            node["conclusion"] = "SUCCESS"
        context = dict(base="main", base_sha="2" * 40, target_sha="2" * 40, state="OPEN", draft=False,
                       mergeable="CONFLICTING", merge_state="DIRTY", review="REVIEW_REQUIRED",
                       review_requests=1, unresolved_threads=0)
    return ("https://github.com/example/widgets/pull/7", "1" * 40,
            "SUCCESS" if brief else "FAILURE", nodes), context


def verdict(result):
    if result == "SUCCESS":
        return "PASS"
    if result in FAILURES:
        return "FAIL"
    if result in IN_FLIGHT:
        return "WAIT"
    return "UNKNOWN"


def normalize(node, required):
    kind = node["__typename"]
    if kind == "CheckRun":
        name, url = node["name"], node["detailsUrl"]
        status, conclusion = node["status"], node["conclusion"]
        validate(printable(status) and (conclusion is None or printable(conclusion)))
        if status == "COMPLETED":
            result = conclusion or "UNKNOWN"
            decision = verdict(result)
        else:
            result = status
            decision = "WAIT" if status in IN_FLIGHT else "UNKNOWN"
    elif kind == "StatusContext":
        name, url, result = node["context"], node["targetUrl"], node["state"]
        decision = verdict(result)
    else:
        raise Problem("UNKNOWN_TYPE", "Unrecognized check type. No verdict issued.")
    validate(printable(name) and printable(result))
    # External providers can include credentials in their target URLs.
    link = JOB_URL.fullmatch(url) if isinstance(url, str) else None
    safe_url = url if link and link[1].split("/")[1] not in (".", "..") else None
    return dict(id=node["id"], kind=kind, name=name, result=result, decision=decision,
                required=name in required, url=safe_url)


def report(snapshot_data, required, demo, expectations):
    url, head, rollup, nodes = snapshot_data
    jobs = [normalize(node, required) for node in nodes]
    jobs.sort(key=lambda j: (ORDER.index(j["decision"]), j["name"], j["id"]))
    missing = sorted(required - {j["name"] for j in jobs})
    counts = Counter(j["decision"] for j in jobs)
    states = set(counts) | {verdict(rollup)}
    groups = []
    for prefix, expected in expectations:
        matches = [j for j in jobs if j["name"].startswith(prefix)]
        distinct = len({j["name"] for j in matches})
        for job in matches:
            job["required"] = True
        groups.append(dict(prefix=prefix, expected=expected, matched=len(matches), distinct=distinct))
        if not (len(matches) == distinct == expected):
            states.add("UNKNOWN")
    if missing or not jobs:
        states.add("UNKNOWN")
    decision = next(state for state in ORDER if state in states)
    return dict(url=url, head=head, demo=demo, rollup=rollup, decision=decision,
                counts={k: counts[k] for k in ORDER}, missing=missing, groups=groups, jobs=jobs)


def repo_pages(repo, limit, query):
    """A bounded prefix in creation order. Refuse gaps, duplicates or a changing count."""
    owner, name = repo.split("/")
    rows, cursors = {}, set()
    total, cursor = None, None
    while len(rows) < limit:
        size = min(QUEUE_PAGE, limit - len(rows))
        params = dict(owner=owner, repo=name, size=size)
        if cursor:
            params["cursor"] = cursor
        result = graphql(query, params)["repository"]
        validate(result["nameWithOwner"].lower() == repo.lower())
        page = result["pullRequests"]
        if total is None:
            total = page["totalCount"]
        validate(type(page["totalCount"]) is int and page["totalCount"] == total)
        validate(len(page["nodes"]) == min(size, total - len(rows)))
        for pr in page["nodes"]:
            n = pr["number"]
            validate(type(n) is int and n > 0 and n not in rows)
            validate(pr["url"].lower() == f"https://github.com/{repo}/pull/{n}".lower())
            validate(re.fullmatch("[0-9a-f]{40}", pr["headRefOid"]))
            rows[n] = pr
        info = page["pageInfo"]
        validate(info["hasNextPage"] is (len(rows) < total))
        if not info["hasNextPage"]:
            break
        cursor = info["endCursor"]
        validate(printable(cursor) and cursor not in cursors)
        cursors.add(cursor)
    return total, list(rows.values())


def queue_pins(prs):
    targets, pins = {}, []
    for pr in prs:
        base = base_info(pr)
        target = targets.setdefault(base["base"], base["target_sha"])
        validate(target == base["target_sha"])
        pins.append((pr["number"], pr["headRefOid"], base))
    return pins


def next_step(item):
    """Route evidence to someone who can check it, without guessing permissions."""
    actions = item["actions"]
    if item["draft"]:
        return "author", "Finish draft"
    if "VERIFY_BASE" in actions:
        return "maintainer", "Verify target branch"
    if "RESOLVE_CONFLICT" in actions:
        return "author", "Resolve conflicts"
    if "ADDRESS_CHANGES" in actions or "CHECK_THREADS" in actions:
        return "author", "Check review feedback"
    if item["ci"] == "FAIL":
        return "investigator", "Inspect failed checks"
    if item["ci"] == "WAIT":
        return "ci", "Wait for checks"
    if item["ci"] == "UNKNOWN":
        return "investigator", "Verify CI coverage"
    if any(action.startswith("VERIFY_") for action in actions):
        return "maintainer", "Verify incomplete signals"
    if "REVIEW_REQUESTED" in actions:
        return "reviewer", "Review already requested"
    if "GET_REVIEW" in actions:
        return "author", "Request review"
    if "CHECK_BASE" in actions:
        return "author", "Check target updates"
    return "maintainer", "Check merge rules"


def queue_item(pr):
    commit, = pr["commits"]["nodes"]
    head, rollup = commit["commit"]["oid"], commit["commit"]["statusCheckRollup"]
    validate(head == pr["headRefOid"] and pr["state"] == "OPEN")
    state, nodes, gaps = None, [], []
    if rollup is not None:
        state, checks = rollup["state"], rollup["contexts"]
        nodes, total = checks["nodes"], checks["totalCount"]
        validate(printable(state) and type(total) is int and len(nodes) == min(total, 100))
        validate(checks["pageInfo"]["hasNextPage"] is (total > 100))
        validate(all(printable(node["id"]) for node in nodes))
        validate(len({node["id"] for node in nodes}) == len(nodes))
        if total > 100:
            gaps.append("checks")
    ci = report((pr["url"], head, state, nodes), set(), False, [])
    if gaps and ci["decision"] == "PASS":
        ci["decision"] = "UNKNOWN"
    item = brief_report(ci, pr_context(pr))
    if item["unresolved_threads"] is None:
        gaps.append("threads")
    refs = pr["closingIssuesReferences"]
    validate(type(refs["totalCount"]) is int and len(refs["nodes"]) == min(10, refs["totalCount"]))
    issues = [node["url"] for node in refs["nodes"]]
    validate(len(set(issues)) == len(issues))
    for link in issues:
        match = re.fullmatch(r"https://github\.com/" + REPO + "/issues/" + NUMBER, link)
        validate(match and match[1].split("/")[1] not in (".", ".."))
    if refs["totalCount"] > 10:
        gaps.append("issues")
    # Titles come from contributors. Strip control and direction override characters.
    validate(isinstance(pr["title"], str))
    title = "".join(c if printable(c) else " " for c in pr["title"])
    failed = [j for j in ci["jobs"] if j["kind"] == "CheckRun" and j["result"] == "FAILURE"]
    actor, step = next_step(item)
    item.update(number=pr["number"], title=title, issues=issues, partial=gaps,
                next_actor=actor, next_step=step, failures=failed)
    return item


def failure_signatures(ids):
    """Use exact failure annotations in memory only. Never print the source text."""
    messages = {}
    partial = len(ids) > 100
    for start in range(0, min(len(ids), 100), 20):
        batch = ids[start:start+20]
        nodes = graphql(ANNOTATIONS_QUERY, {"ids": batch})["nodes"]
        validate(len(nodes) == len(batch))
        for uid, node in zip(batch, nodes):
            if node is None:
                partial = True
                continue
            validate(node["id"] == uid)
            annotations = node["annotations"]
            count = annotations["totalCount"]
            validate(type(count) is int and len(annotations["nodes"]) == min(count, 3))
            partial |= count > 3
            messages[uid] = set()
            for note in annotations["nodes"]:
                msg = note["message"].strip()
                if (note["annotationLevel"] == "FAILURE" and msg and
                        not re.fullmatch(r"Process completed with exit code \d+\.?", msg)):
                    messages[uid].add(msg)
    return messages, partial


def failure_label(message):
    # Only interpolate restricted numeric fields. Other annotations may contain secrets.
    match = re.match(r"The version '([0-9.]{1,12})' with architecture 'x64' was not found "
                     r"for Ubuntu ([0-9.]{1,12})\.", message)
    if match and "githubusercontent.com/actions/python-versions/" in message:
        return f"Python {match[1]} unavailable on Ubuntu {match[2]} x64"
    return "Matching failure annotation"


def group_queue(repo, total, items, messages, partial, demo=False):
    by_issue, by_error = defaultdict(list), defaultdict(dict)
    for item in items:
        for url in item["issues"]:
            by_issue[url].append(item["number"])
        for job in item["failures"]:
            for message in sorted(messages.get(job["id"], ())):
                by_error[message].setdefault(item["number"], job)
    issues = [dict(url=url, prs=prs) for url, prs in sorted(by_issue.items()) if len(prs) > 1]
    groups = []
    for msg, matches in by_error.items():
        if len(matches) > 1:
            groups.append(dict(label=failure_label(msg), prs=list(matches),
                               examples=[dict(pr=n, name=j["name"], url=j["url"])
                                         for n, j in matches.items()]))
    groups.sort(key=lambda g: -len(g["prs"]))
    repeated = {n for group in groups for n in group["prs"]}
    for item in items:
        if item["number"] in repeated and item["next_actor"] == "investigator":
            item.update(next_actor="maintainer", next_step="Compare shared CI failure")
    counts = Counter(item["ci"] for item in items)
    return dict(repository=repo, demo=demo, total=total, scanned=len(items),
                truncated=total > len(items), annotations_partial=partial,
                counts={k: counts[k] for k in ORDER}, items=items,
                shared_issues=issues, shared_failures=groups)


def repo_report(repo, limit):
    total, prs = repo_pages(repo, limit, QUEUE_QUERY)
    pins = queue_pins(prs)
    items = [queue_item(pr) for pr in prs]
    ids = list(dict.fromkeys(job["id"] for item in items for job in item["failures"]))
    messages, partial = failure_signatures(ids)
    final_total, current = repo_pages(repo, limit, PINS_QUERY)
    if final_total != total or pins != queue_pins(current):
        raise Problem("QUEUE_MOVED", "Open PRs, heads or targets changed. Run a fresh scan.")
    return group_queue(repo, total, items, messages, partial)


def demo_queue(limit):
    items, messages = [], {}
    issue = "https://github.com/example/widgets/issues/5"
    for n in (10, 9, 8, 7):
        source, context = demo_snapshot(True)
        url = f"https://github.com/example/widgets/pull/{n}"
        context.update(mergeable="MERGEABLE", merge_state="CLEAN")
        nodes = source[3]
        if n in (10, 9):
            uid = f"example-failure-{n}"
            nodes[0].update(id=uid, conclusion="FAILURE")
            messages[uid] = {"Build environment unavailable"}
        if n == 7:
            context.update(mergeable="CONFLICTING", merge_state="DIRTY", target_sha="3"*40)
        ci = report((url, f"{n:x}"*40, "FAILURE" if n >= 9 else "SUCCESS", nodes), set(), True, [])
        item = brief_report(ci, context)
        actor, step = next_step(item)
        titles = {10: "Handle blank input", 9: "Check file size",
                  8: "Reject empty text", 7: "Fix nested widgets"}
        item.update(number=n, title=titles[n],
                    next_actor=actor, next_step=step, issues=[issue] if n in (10, 8) else [],
                    failures=[j for j in ci["jobs"] if j["decision"] == "FAIL"], partial=[])
        items.append(item)
    return group_queue("example/widgets", len(items), items[:limit], messages, False, demo=True)


def render_queue(data):
    def numbers(group):
        return " ".join(f"#{n}" for n in group["prs"])

    prefix = "[DEMO] " if data["demo"] else ""
    counts = " · ".join(f"{data['counts'][k]} {k.lower()}" for k in ORDER)
    print(f"{prefix}{data['repository']} | {data['scanned']}/{data['total']} open | {counts}")
    if data["truncated"]:
        print("Limited scan. Groups cover only the PRs shown.")
    if data["annotations_partial"]:
        print("Failure annotations incomplete. Check the individual jobs.")
    for group in data["shared_failures"]:
        print(f"  {group['label']} · {numbers(group)}")
        sample = group["examples"][0]
        if sample["url"]:
            print("    " + sample["url"])
    for issue in data["shared_issues"]:
        print(f"  Compare {numbers(issue)} · {issue['url']}")
    for item in data["items"]:
        gaps = " | partial " + ", ".join(item["partial"]) if item["partial"] else ""
        print(f"#{item['number']} @{item['head'][:7]} | {item['title'][:80]}")
        failed = " " + item["first_failure"][:40] if item["first_failure"] else ""
        print(f"  CI {item['ci']}{failed} · {item['merge_state']} | {item['next_actor']} · "
              f"{item['next_step']}{base_label(item)}{gaps}")


def parse(argv):
    common = Parser(add_help=False, allow_abbrev=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="write a machine-readable report")
    common.add_argument("--demo", action="store_true", default=argparse.SUPPRESS,
                        help="use the built-in offline example")
    parser = Parser(prog=PROGRAM, parents=[common], allow_abbrev=False,
                    description=f"Read GitHub PRs. Try {PROGRAM} 'owner/repo#123' or repo --demo.",
                    epilog="Exit 0 no detected issue, 1 error, 2 needs attention, 3 head mismatch.")
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    commands = parser.add_subparsers(required=True, dest="command")

    def command(name, description):
        return commands.add_parser(name, parents=[common], allow_abbrev=False,
                                   help=description, description=description)

    command("doctor", "Check the runtime and gh login, or try --demo offline.")
    repo = command("repo", "Group open PRs by shared issues and CI failures, with next steps.")
    repo.add_argument("target", nargs="?", help="OWNER/REPO. Omit for --demo.")
    repo.add_argument("--limit", type=int, default=50, help="newest open PRs, 1–100 (default 50)")
    query = command("query", "Print the fixed read-only GraphQL query and variables offline.")
    query.add_argument("target", help="PR URL or OWNER/REPO#NUMBER")
    brief = command("brief", "One-line PR triage. The command name is optional.")
    pr = command("pr", "Read CI only. Use --sha and repeat --require NAME.")
    for mode in (brief, pr):
        mode.add_argument("target", nargs="?", help="PR URL or OWNER/REPO#NUMBER. Omit for --demo.")
        mode.add_argument("--sha", help="require this head SHA or 7–40 character hex prefix")
    pr.add_argument("--require", action="append", default=[], metavar="NAME",
                    help="verify an exact job name, including matrix parameters")
    pr.add_argument("--expect-prefix", action="append", default=[], nargs=2,
                    metavar=("PREFIX", "COUNT"),
                    help="require exactly COUNT checks with distinct names starting with PREFIX")
    pr.add_argument("--all", action="store_true", help="also print every successful check")
    first = next((a for a in argv if a not in ("--json", "--demo")), None)
    if first not in ("pr", "repo", "doctor", "brief", "query", "--help", "-h", "--version"):
        argv = ["brief", *argv]
    args = parser.parse_args(argv)
    args.demo = getattr(args, "demo", False)
    if args.command == "repo":
        if not 1 <= args.limit <= 100 or bool(args.target) == args.demo:
            raise Problem("USAGE", "Give OWNER/REPO or --demo and a limit from 1 to 100.")
        if not args.demo and (not re.fullmatch(REPO, args.target) or
                              args.target.split("/")[1] in (".", "..")):
            raise Problem("INVALID_REPO", "Use OWNER/REPO.")
    if args.command == "query" and args.demo:
        parser.error("query needs a real target")
    if args.command in ("pr", "brief"):
        if bool(args.target) == args.demo or (args.demo and args.sha is not None):
            raise Problem("USAGE", "Give a PR target, or use --demo without a target or SHA.")
        if args.sha is not None and not re.fullmatch("[0-9a-fA-F]{7,40}", args.sha):
            raise Problem("INVALID_SHA", "Expected 7 to 40 hexadecimal characters.")
    if args.command == "pr":
        if not all(printable(name) for name in args.require):
            raise Problem("INVALID_JOB", "Use an exact printable job name.")
        for prefix, n in args.expect_prefix:
            if not printable(prefix) or not re.fullmatch(r"[1-9][0-9]{0,3}", n) or int(n) > 1000:
                raise Problem("USAGE", "Use --expect-prefix PREFIX COUNT with a count of 1 to 1000.")
    return args


def render(data, show_all=False):
    if "error" in data:
        print(data["error"], data["message"])
        if "head" in data:
            print(f"  expected {data['expected']}  current {data['head']}")
        return
    if "query" in data:
        print(data["query"])
        print(json.dumps(data["variables"]))
        return
    if "items" in data:
        render_queue(data)
        return
    prefix = "[DEMO] " if data["demo"] else ""
    if "actions" in data:
        print(prefix + brief_line(data))
        return
    if "version" in data:
        print(f"{prefix}{PROGRAM} {VERSION}  Python {data['python']}  "
              f"{data['endpoint']}  {data.get('login', 'built-in example')}")
        return
    counts = data["counts"]
    print(f"{prefix}{data['decision']}  {data['url']}  @ {data['head']}")
    print(f"GitHub {data['rollup'] or 'NO ROLLUP'}  |  {counts['PASS']} passed, "
          f"{counts['FAIL']} failed, {counts['WAIT']} pending, {counts['UNKNOWN']} inconclusive")
    if not data["jobs"]:
        print("  No checks reported for this head.")
    for group in data["groups"]:
        print(f"  {group['prefix']!r}  {group['matched']} matched, "
              f"{group['distinct']} distinct, {group['expected']} expected")
    for name in data["missing"]:
        print(f"  MISSING         {name}")
    for job in data["jobs"]:
        if show_all or job["required"] or job["decision"] != "PASS":
            print(f"  {job['result']:<15} {job['name']}")
            if job["url"] and job["decision"] != "PASS":
                print("  " + job["url"])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    code = 0
    try:
        args = parse(argv)
        if args.command == "doctor":
            data = doctor(args.demo)
        elif args.command == "repo":
            data = demo_queue(args.limit) if args.demo else repo_report(args.target, args.limit)
            if (data["truncated"] or data["annotations_partial"] or
                    any(i["actions"] or i["partial"] for i in data["items"])):
                code = 2
        elif args.command == "query":
            data = dict(query=QUERY, variables=resolve(args.target))
        else:
            brief = args.command == "brief"
            source, context = (demo_snapshot(brief) if args.demo else
                               snapshot(resolve(args.target), (args.sha or "").lower(), brief))
            if brief:
                data = brief_report(report(source, set(), args.demo, []), context)
                code = 2 if data["actions"] else 0
            else:
                groups = [(prefix, int(n)) for prefix, n in args.expect_prefix]
                data = report(source, set(args.require), args.demo, groups)
                code = 0 if data["decision"] == "PASS" else 2
    except Problem as exc:
        data = exc.report
        code = 3 if data["error"] == "HEAD_MOVED" else 1
    except (KeyError, TypeError, IndexError, AttributeError, ValueError):
        data = dict(error="INVALID_RESPONSE", message="Unexpected GitHub response. No verdict issued.")
        code = 1
    if "--json" in argv:
        print(json.dumps(data, sort_keys=True))
    else:
        render(data, "--all" in argv)
    return code


if __name__ == "__main__":
    sys.exit(main())
