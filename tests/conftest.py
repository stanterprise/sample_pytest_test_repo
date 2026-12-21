"""Fixtures and hooks for the Acme Shop suite.

The Acme Shop app is started once per session by the controlling pytest process
(the xdist controller, or the only process without xdist) and shared with workers
through ``ACME_BASE_URL``. Set ``ACME_BASE_URL`` yourself to test an app that is
already running.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator

import httpx
import pytest

pytest.register_assert_rewrite("tests.support")

from tests.support import shop  # noqa: E402
from tests.support.chaos import chaos  # noqa: E402
from tests.support.data import ADMIN, run_email_suffix  # noqa: E402
from tests.support.results import ResultsCollector  # noqa: E402
from tests.support.server import ROOT, AcmeServer  # noqa: E402

_SERVER_KEY = pytest.StashKey[AcmeServer]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("acme", "Acme Shop sample suite")
    group.addoption(
        "--shard",
        default=None,
        metavar="I/N",
        help="Run only shard I of N (1-based); tests are dealt round-robin in collection order.",
    )
    group.addoption(
        "--acme-results",
        default="test-results/results.json",
        metavar="PATH",
        help="Where to write the outcome summary read by scripts/verify_run.py.",
    )


def _is_controller(config: pytest.Config) -> bool:
    return not hasattr(config, "workerinput")


def _parse_shard(value: str) -> tuple[int, int]:
    try:
        index, total = (int(part) for part in value.split("/"))
    except ValueError:
        raise pytest.UsageError(f"--shard expects I/N, got {value!r}") from None
    if not 1 <= index <= total:
        raise pytest.UsageError(f"--shard index must be between 1 and {total}, got {index}")
    return index, total


def pytest_configure(config: pytest.Config) -> None:
    shard = config.getoption("shard")
    if shard:
        _parse_shard(shard)
    if not _is_controller(config):
        return
    os.environ.setdefault("ACME_RUN_TAG", secrets.token_hex(4))
    config.pluginmanager.register(
        ResultsCollector(ROOT / config.getoption("acme_results"), shard), "acme-results"
    )
    if config.option.collectonly or os.environ.get("ACME_BASE_URL"):
        return
    server = AcmeServer(ROOT / "test-results" / "acme-server.log")
    server.start()
    config.stash[_SERVER_KEY] = server
    os.environ["ACME_BASE_URL"] = server.base_url


def pytest_unconfigure(config: pytest.Config) -> None:
    server = config.stash.get(_SERVER_KEY, None)
    if server is not None:
        server.stop()
        del config.stash[_SERVER_KEY]
        os.environ.pop("ACME_BASE_URL", None)


def pytest_report_header(config: pytest.Config) -> list[str]:
    state = f"on (rate {chaos.rate})" if chaos.enabled else "off"
    lines = [f"acme: app {os.environ.get('ACME_BASE_URL', 'not started')}, chaos {state}"]
    if config.getoption("shard"):
        lines.append(f"acme: shard {config.getoption('shard')}")
    return lines


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    shard = config.getoption("shard")
    if not shard:
        return
    index, total = _parse_shard(shard)
    # Every xdist worker collects the same items in the same order, so the split agrees.
    selected = [item for position, item in enumerate(items) if position % total == index - 1]
    deselected = [item for position, item in enumerate(items) if position % total != index - 1]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> None:
    # Attach faults rolled during this phase, including inside class/module fixtures.
    item.user_properties.extend(("chaos", fault) for fault in chaos.drain())


@pytest.fixture(scope="session")
def base_url() -> str:
    url = os.environ.get("ACME_BASE_URL")
    if not url:
        pytest.fail("ACME_BASE_URL is not set and the Acme Shop app was not started")
    return url


@pytest.fixture
def http(base_url: str) -> Iterator[httpx.Client]:
    """An anonymous client; cookies set by the app stay within one test."""
    with shop.client(base_url) as client:
        yield client


@pytest.fixture(scope="session")
def _cleanup_run_accounts(base_url: str) -> Iterator[None]:
    yield
    with shop.client(base_url) as client:
        shop.expect_ok(client.post("/api/login", json=ADMIN.as_login()))
        shop.expect_ok(
            client.delete("/api/admin/users", params={"emailSuffix": run_email_suffix()})
        )


@pytest.fixture(scope="session")
def account(base_url: str, _cleanup_run_accounts: None) -> shop.Account:
    """One shopper per process keeps parallel xdist workers isolated in the shared app."""
    with shop.client(base_url) as client:
        return shop.create_account(client, os.environ.get("PYTEST_XDIST_WORKER", "main"))


@pytest.fixture
def api(base_url: str, account: shop.Account) -> Iterator[httpx.Client]:
    """The worker shopper's client, starting every test with an empty cart and no orders."""
    with shop.client(base_url, account.token) as client:
        shop.expect_ok(client.delete("/api/me/data"))
        yield client


@pytest.fixture
def other_shopper(base_url: str, _cleanup_run_accounts: None) -> Iterator[httpx.Client]:
    with shop.client(base_url) as anonymous:
        account = shop.create_account(anonymous, "other")
    with shop.client(base_url, account.token) as client:
        yield client


@pytest.fixture
def admin_api(base_url: str) -> Iterator[httpx.Client]:
    with shop.client(base_url) as client:
        token = shop.expect_ok(client.post("/api/login", json=ADMIN.as_login())).json()["token"]
    with shop.client(base_url, token) as client:
        yield client
