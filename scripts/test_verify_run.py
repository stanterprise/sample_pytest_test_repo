import json

import pytest
from verify_run import analyze, check_delivery, classify, main, parse_planned


def outcome(nodeid: str, status: str = "passed", markers: tuple[str, ...] = (), **extra) -> dict:
    return {"nodeid": nodeid, "status": status, "markers": list(markers), "chaos": [], **extra}


def shard(*tests: dict, name: str | None = None, errors: tuple[str, ...] = ()) -> dict:
    return {"shard": name, "exitstatus": 0, "errors": list(errors), "tests": list(tests)}


def test_passes_clean_runs() -> None:
    result = analyze(
        [shard(outcome("t::a"), outcome("t::b", "xfailed"), outcome("t::c", "skipped"))],
        strict=True,
    )
    assert result.problems == []
    assert (result.counts["passed"], result.counts["xfailed"], result.counts["skipped"]) == (
        1,
        1,
        1,
    )


@pytest.mark.parametrize("status", ["flaky", "failed", "error", "xpassed"])
def test_tolerates_chaos_outcomes_only_outside_strict_mode(status: str) -> None:
    run = [shard(outcome("t::chaos", status, ("flaky",), chaos=["boom (p=0.10)"]))]
    relaxed = analyze(run)
    assert relaxed.problems == []
    assert relaxed.chaos_outcomes[0][2] == ["boom (p=0.10)"]
    assert analyze(run, strict=True).problems == [f"{status}: t::chaos"]


@pytest.mark.parametrize(
    ("status", "expected"), [("flaky", "chaos-flaky"), ("error", "chaos-failed")]
)
def test_classifies_unstable_tests_as_chaos(status: str, expected: str) -> None:
    assert classify(outcome("t::u", status, ("unstable",)), strict=False) == expected


def test_flags_failures_outside_chaos_tests_with_their_message() -> None:
    result = analyze([shard(outcome("t::bug", "failed", ("api",), message="E   assert 1 == 2"))])
    assert result.problems == ["failed: t::bug — E   assert 1 == 2"]


def test_reports_missing_duplicate_and_collection_problems() -> None:
    result = analyze(
        [
            shard(outcome("t::a"), name="1/2", errors=("collection error in t: boom",)),
            shard(outcome("t::a"), name="2/2"),
        ],
        planned=["t::a", "t::b"],
    )
    assert result.problems == [
        "shard 1/2: collection error in t: boom",
        "reported by 2 shards: t::a",
        "missing from results: t::b",
    ]
    assert result.counts["missing"] == 1


def test_an_empty_run_is_a_problem() -> None:
    assert analyze([shard()]).problems == ["the results contain no tests"]


def test_parses_collect_only_output() -> None:
    text = "tests/a.py::test_x\ntests/a.py::TestY::test_z[US-1]\n\n2 tests collected in 0.01s\n"
    assert parse_planned(text) == ["tests/a.py::test_x", "tests/a.py::TestY::test_z[US-1]"]


class FakeObserver:
    def __init__(self, *responses: object) -> None:
        self.responses = list(responses)
        self.now = 0.0
        self.urls: list[str] = []

    def fetch(self, url: str) -> dict:
        self.urls.append(url)
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def run(run_id: str, total: int, running: int = 0) -> dict:
    return {"runs": [{"id": run_id, "statistics": {"total": total, "running": running}}]}


def test_waits_until_observer_stored_every_test() -> None:
    fake = FakeObserver({"runs": []}, run("r 1", 3, running=1), run("r 1", 3))
    assert (
        check_delivery(
            "https://o.test/", "r 1", 3, fetch=fake.fetch, sleep=fake.sleep, clock=lambda: fake.now
        )
        == []
    )
    assert fake.urls[0] == "https://o.test/api/runs?runId=r+1"
    assert len(fake.urls) == 3


def test_times_out_with_the_last_known_state() -> None:
    fake = FakeObserver(run("r", 2))
    problems = check_delivery(
        "https://o.test",
        "r",
        5,
        timeout=10,
        interval=5,
        fetch=fake.fetch,
        sleep=fake.sleep,
        clock=lambda: fake.now,
    )
    assert problems == [
        "Observer run r incomplete after 10s: Observer has 2/5 tests (0 still running)"
    ]


def test_main_writes_the_step_summary(tmp_path, monkeypatch, capsys) -> None:
    results = tmp_path / "results.json"
    results.write_text(json.dumps(shard(outcome("t::a", "failed", ("flaky",)))))
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("OBSERVER_API_BASE_URL", raising=False)

    assert main(["--results", str(results)]) == 0
    assert main(["--results", str(results), "--strict"]) == 1
    assert "chaos-failed" in capsys.readouterr().out
    assert summary.read_text().count("## Lifelike run verification") == 2
