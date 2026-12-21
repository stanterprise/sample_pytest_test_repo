"""Writes a per-process JSON summary of test outcomes for scripts/verify_run.py.

JUnit XML drops pytest-rerunfailures attempts, so a rerun-then-pass test would look
like a plain pass. This collector keeps reruns, xfail details, markers and injected
chaos faults. It runs where reports are logged: the xdist controller, or the single
process without xdist.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pytest

TRACKED_MARKERS = ("smoke", "api", "slow", "flaky", "unstable")


@dataclass
class RecordedTest:
    nodeid: str
    markers: list[str] = field(default_factory=list)
    status: str = "passed"
    reruns: int = 0
    duration: float = 0.0
    skip_reason: str | None = None
    message: str | None = None
    chaos: list[str] = field(default_factory=list)
    _failed_phase: str | None = None
    _skipped: bool = False
    _xfail: bool = False

    def record(self, report: pytest.TestReport) -> None:
        for key, value in report.user_properties:
            if key == "chaos" and value not in self.chaos:
                self.chaos.append(value)
        self.duration += report.duration
        if report.outcome == "rerun":
            self.reruns += 1
            self._failed_phase, self._skipped, self._xfail = None, False, False
            return
        if report.failed and self._failed_phase in (None, "teardown"):
            self._failed_phase = report.when
            self.message = _first_line(report.longreprtext)
        elif report.skipped:
            self._skipped = True
            self._xfail = hasattr(report, "wasxfail")
            if isinstance(report.longrepr, tuple):
                self.skip_reason = str(report.longrepr[2]).removeprefix("Skipped: ")
        elif report.when == "call" and hasattr(report, "wasxfail"):
            self._xfail = True

    def finish(self) -> None:
        if self._failed_phase == "call":
            self.status = "failed"
        elif self._failed_phase is not None:
            self.status = "error"
        elif self._skipped:
            self.status = "xfailed" if self._xfail else "skipped"
        elif self._xfail:
            self.status = "xpassed"
        else:
            self.status = "flaky" if self.reruns else "passed"


def _first_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    errors = [line for line in lines if line.startswith("E ")]
    return (errors[0] if errors else lines[-1] if lines else "")[:300]


class ResultsCollector:
    def __init__(self, path: Path, shard: str | None) -> None:
        self.path = path
        self.shard = shard
        self.tests: dict[str, RecordedTest] = {}
        self.errors: list[str] = []

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed:
            self.errors.append(
                f"collection error in {report.nodeid}: {_first_line(report.longreprtext)}"
            )

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        outcome = self.tests.get(report.nodeid)
        if outcome is None:
            markers = [name for name in TRACKED_MARKERS if name in report.keywords]
            outcome = self.tests[report.nodeid] = RecordedTest(report.nodeid, markers)
        outcome.record(report)

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        tests = []
        for outcome in self.tests.values():
            outcome.finish()
            tests.append({k: v for k, v in asdict(outcome).items() if not k.startswith("_")})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "shard": self.shard,
            "exitstatus": int(exitstatus),
            "errors": self.errors,
            "tests": tests,
        }
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
