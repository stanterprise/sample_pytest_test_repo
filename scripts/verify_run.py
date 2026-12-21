#!/usr/bin/env python3
"""Verify the outcome of a lifelike pytest run.

Chaos tests (marked ``flaky`` or ``unstable``) may fail or be flaky by design. Anything
else that does not pass, a planned test that never reported, a collection error, or a
run Observer did not fully receive fails verification.

Inputs:
  --results FILE        results JSON written by tests/support/results.py (repeat per shard)
  --planned FILE        output of ``pytest --collect-only -q``
  --strict              treat chaos outcomes as problems too (use with CHAOS=off)
  --observer-api URL    with --run-id: wait until Observer stored every reported test
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CHAOS_MARKERS = {"flaky", "unstable"}
OUTCOMES = ("passed", "xfailed", "skipped", "chaos-flaky", "chaos-failed", "problem")


@dataclass
class Analysis:
    counts: dict[str, int]
    problems: list[str] = field(default_factory=list)
    chaos_outcomes: list[tuple[str, str, list[str]]] = field(default_factory=list)


def classify(test: dict[str, Any], strict: bool) -> str:
    status = test["status"]
    if status in ("passed", "xfailed", "skipped"):
        return status
    chaos = bool(CHAOS_MARKERS.intersection(test.get("markers", [])))
    if chaos and not strict:
        return "chaos-flaky" if status == "flaky" else "chaos-failed"
    return "problem"


def parse_planned(text: str) -> list[str]:
    """Node ids from ``pytest --collect-only -q`` (everything before the summary line)."""
    planned = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            break
        if "::" in line:
            planned.append(line)
    return planned


def analyze(
    shards: Iterable[dict[str, Any]], *, strict: bool = False, planned: list[str] | None = None
) -> Analysis:
    result = Analysis(counts=dict.fromkeys(OUTCOMES, 0))
    seen: Counter[str] = Counter()
    total = 0
    for shard in shards:
        label = f"shard {shard['shard']}" if shard.get("shard") else "run"
        result.problems.extend(f"{label}: {error}" for error in shard.get("errors", []))
        for test in shard.get("tests", []):
            total += 1
            seen[test["nodeid"]] += 1
            outcome = classify(test, strict)
            result.counts[outcome] += 1
            if outcome == "problem":
                detail = f" — {test['message']}" if test.get("message") else ""
                result.problems.append(f"{test['status']}: {test['nodeid']}{detail}")
            elif outcome.startswith("chaos-"):
                result.chaos_outcomes.append((outcome, test["nodeid"], test.get("chaos", [])))

    result.counts["total"] = total
    for nodeid, count in seen.items():
        if count > 1:
            result.problems.append(f"reported by {count} shards: {nodeid}")
    if planned is not None:
        missing = [nodeid for nodeid in planned if nodeid not in seen]
        result.problems.extend(f"missing from results: {nodeid}" for nodeid in missing)
        result.counts["planned"] = len(planned)
        result.counts["missing"] = len(missing)
    if total == 0:
        result.problems.append("the results contain no tests")
    return result


Fetch = Callable[[str], dict[str, Any]]


def _fetch_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.load(response)


def check_delivery(
    api_base_url: str,
    run_id: str,
    expected_tests: int,
    *,
    timeout: float = 120,
    interval: float = 5,
    fetch: Fetch = _fetch_json,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[str]:
    """Wait until Observer reports every test of ``run_id`` as finished."""
    url = f"{api_base_url.rstrip('/')}/api/runs?{urllib.parse.urlencode({'runId': run_id})}"
    deadline = clock() + timeout
    last = "the run has not appeared in Observer"
    while True:
        try:
            runs = [run for run in fetch(url).get("runs", []) if run.get("id") == run_id]
            if runs:
                stats = runs[0].get("statistics") or {}
                stored, running = stats.get("total", 0), stats.get("running", 0)
                if stored >= expected_tests and running == 0:
                    return []
                last = f"Observer has {stored}/{expected_tests} tests ({running} still running)"
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last = f"Observer API request failed: {exc}"
        if clock() >= deadline:
            return [f"Observer run {run_id} incomplete after {timeout:.0f}s: {last}"]
        sleep(interval)


def render_markdown(analysis: Analysis, delivery_problems: list[str], run_url: str | None) -> str:
    lines = ["## Lifelike run verification", ""]
    if run_url:
        lines += [f"Observer run: {run_url}", ""]
    lines += ["| Outcome | Tests |", "| --- | ---: |"]
    lines += [f"| {name} | {value} |" for name, value in analysis.counts.items()]
    if analysis.chaos_outcomes:
        lines += ["", "<details><summary>Intentional chaos outcomes</summary>", ""]
        for outcome, nodeid, injected in analysis.chaos_outcomes:
            suffix = f" — {'; '.join(injected)}" if injected else ""
            lines.append(f"- **{outcome}** `{nodeid}`{suffix}")
        lines += ["", "</details>"]
    problems = analysis.problems + delivery_problems
    lines += [
        "",
        f"### ❌ {len(problems)} problem(s)" if problems else "### ✅ No harness problems",
    ]
    lines += [f"- {problem}" for problem in problems[:100]]
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--results", action="append", required=True, type=Path)
    parser.add_argument("--planned", type=Path)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--observer-api", default=os.environ.get("OBSERVER_API_BASE_URL"))
    parser.add_argument("--run-id", default=os.environ.get("STANTERPRISE_RUN_ID"))
    parser.add_argument("--delivery-timeout", type=float, default=180)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    shards = [json.loads(path.read_text(encoding="utf-8")) for path in args.results]
    planned = parse_planned(args.planned.read_text(encoding="utf-8")) if args.planned else None
    analysis = analyze(shards, strict=args.strict, planned=planned)

    delivery_problems: list[str] = []
    run_url = None
    if args.observer_api:
        if not args.run_id:
            delivery_problems.append("--observer-api needs --run-id (or STANTERPRISE_RUN_ID)")
        else:
            run_url = (
                f"{args.observer_api.rstrip('/')}/runs/{urllib.parse.quote(args.run_id, safe='')}"
            )
            delivery_problems = check_delivery(
                args.observer_api,
                args.run_id,
                analysis.counts["total"],
                timeout=args.delivery_timeout,
            )

    markdown = render_markdown(analysis, delivery_problems, run_url)
    sys.stdout.write(markdown)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(markdown)
    return 1 if analysis.problems or delivery_problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
