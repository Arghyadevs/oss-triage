"""Read-only, head-pinned GitHub CI snapshots. Python 3.9+, standard library."""
import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter

VERSION = "0.3.0"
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
BRIEF_QUERY = QUERY.replace(
    "headRefOid", """headRefOid baseRefName baseRefOid state isDraft
      mergeable mergeStateStatus reviewDecision
      reviewRequests(first: 1) { totalCount }
      reviewThreads(first: 100) {
        totalCount
        pageInfo { hasNextPage }
        nodes { id isResolved }
      }""", 1
)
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
    cmd = ["gh", "api", "graphql", "--hostname", "github.com", "-f", "query=" + query]
    for key, value in variables.items():
        cmd.extend(["-F" if key == "number" else "-f", f"{key}={value}"])
    env = dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1",
               GH_NO_EXTENSION_UPDATE_NOTIFIER="1", GH_PAGER="cat")
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=20, env=env,
                              stdin=subprocess.DEVNULL)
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


def pr_context(pr):
    """The context is pinned alongside the head and checked across every page."""
    base, oid = pr["baseRefName"], pr["baseRefOid"]
    state, draft = pr["state"], pr["isDraft"]
    merge, review = pr["mergeable"], pr["reviewDecision"]
    merge_state = pr["mergeStateStatus"]
    requested = pr["reviewRequests"]["totalCount"]
    validate(printable(merge_state) and type(requested) is int and requested >= 0)
    validate(printable(base) and isinstance(oid, str) and re.fullmatch("[0-9a-f]{40}", oid))
    validate(state in ("OPEN", "CLOSED", "MERGED") and type(draft) is bool)
    validate(merge in ("MERGEABLE", "CONFLICTING", "UNKNOWN"))
    validate(review in (None, "APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED"))
    return dict(base=base, base_sha=oid, state=state, draft=draft, mergeable=merge,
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
    failed = next((j["name"] for j in ci["jobs"] if j["decision"] == "FAIL"), None)
    results = Counter(j["result"] for j in ci["jobs"])
    return dict(context, url=ci["url"], head=ci["head"], demo=ci["demo"], ci=ci["decision"],
                rollup=ci["rollup"], skipped=results["SKIPPED"], neutral=results["NEUTRAL"],
                counts=ci["counts"], first_failure=failed, actions=actions)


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
    return f"{ref} @{data['head'][:7]} | CI {jobs} | {steps}"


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
        context = dict(base="main", base_sha="2" * 40, state="OPEN", draft=False,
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


def parse(argv):
    common = Parser(add_help=False, allow_abbrev=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="write a machine-readable report")
    common.add_argument("--demo", action="store_true", default=argparse.SUPPRESS,
                        help="use the built-in offline example")
    parser = Parser(prog=PROGRAM, parents=[common], allow_abbrev=False,
                    description=f"Read one GitHub PR. Try {PROGRAM} 'owner/repo#123' or --demo.",
                    epilog="Exit 0 no detected issue, 1 error, 2 needs attention, 3 head mismatch.")
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    commands = parser.add_subparsers(required=True, dest="command")

    def command(name, description):
        return commands.add_parser(name, parents=[common], allow_abbrev=False,
                                   help=description, description=description)

    command("doctor", "Check the runtime and gh login, or try --demo offline.")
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
    if first not in ("pr", "doctor", "brief", "query", "--help", "-h", "--version"):
        argv = ["brief", *argv]
    args = parser.parse_args(argv)
    args.demo = getattr(args, "demo", False)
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
    except (KeyError, TypeError, IndexError, AttributeError):
        data = dict(error="INVALID_RESPONSE", message="Unexpected GitHub response. No verdict issued.")
        code = 1
    if "--json" in argv:
        print(json.dumps(data, sort_keys=True))
    else:
        render(data, "--all" in argv)
    return code


if __name__ == "__main__":
    sys.exit(main())
