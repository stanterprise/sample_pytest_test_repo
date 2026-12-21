# Observer sample pytest repository

A pytest project that shows how to report to [Observer](https://observer.rocks) with
[`pytest-observer`](https://github.com/stanterprise/pytest-observer). It is the Python sibling of
[sample_playwright_test_repo](https://github.com/stanterprise/sample_playwright_test_repo) and
tests the same app over HTTP.

| Purpose | What runs | When | Pass criteria |
| --- | --- | --- | --- |
| **Demo data** | Lifelike suite with chaos, reported to `grpc.observer.rocks` | [Lifelike suite](.github/workflows/lifelike.yml) at 06:17 and 18:17 UTC | No problems outside chaos tests, every planned test reported, Observer received every test |
| **Lifelike testbed** | The same suite, on demand, with or without chaos | Manual dispatch or locally | Same as above; with chaos off, every test must pass |

Pull requests run [CI](.github/workflows/ci.yml): Ruff, the verifier's unit tests, and the
lifelike suite with chaos off (no Observer reporting).

## Quick start

Requires [uv](https://docs.astral.sh/uv/), Node.js 24 (for the app under test) and a checkout of
`pytest-observer` next to this repository (see [The plugin dependency](#the-plugin-dependency)).

```bash
uv sync
uv run pytest                    # lifelike suite with chaos, results stay local
CHAOS=off uv run pytest -n auto  # chaos off: everything should pass
uv run pytest -m smoke           # smoke tests only
node app/server.mjs              # browse the app at http://localhost:3100
```

Local runs never contact Observer unless you opt in (see [Reporting to Observer](#reporting-to-observer)).

## The app under test: Acme Shop

[app/server.mjs](app/server.mjs) is a dependency-free outdoor gear shop with a REST API, copied
from the Playwright sample. [tests/conftest.py](tests/conftest.py) starts it on a free port for each
session (its log goes to `test-results/acme-server.log`) and stops it afterwards. To test an
instance that is already running, set `ACME_BASE_URL=http://localhost:3100`.

State lives in memory, so every run starts from the same seed.

| Seeded account | Password | Role |
| --- | --- | --- |
| `casey@acme.test` | `demo-pass` | shopper |
| `ada@acme.test` | `admin-pass` | admin |

Each xdist worker registers its own shopper with a per-run e-mail suffix. At session end the
admin deletes every account with that suffix. Requests with `x-simulate-fault: 1` or
`x-simulate-latency: <ms>` make the API fail or slow down.

ACME-142 is a deliberate bug: partial refunds are rounded down to whole dollars. Tests that cover
it are marked `xfail(strict=True)` and stay green until it is fixed.

## Lifelike suite

```
tests/
  conftest.py   app lifecycle, --shard, fixtures (http, api, account, admin_api, ...), cleanup
  test_health.py
  api/          auth, catalog, cart, orders, profile, admin, resilience
  chaos/        test_flaky.py (reruns), test_unstable.py (no reruns)
  support/      HTTP helpers, test data, chaos, app server, results collector
scripts/
  verify_run.py       run verifier
  test_verify_run.py  its unit tests
```

Markers (`--strict-markers` is on): `smoke`, `api`, `slow`, `observer_demo`, `unstable`, and
`flaky` from pytest-rerunfailures. The catalog API smoke test carries `observer_demo` as the
counterpart to `@observer_demo` in the Playwright sample.

### Scenario coverage

- **Organization:** packages, modules, classes, `pytestmark`, parametrization (including `pytest.param` with IDs), and `observer.step` for named steps.
- **Outcomes:** pass, rerun-then-pass (flaky), fail, error in setup and teardown, `xfail`
  (strict expected failure and unexpected strict pass), skip (static and runtime), and
  pytest-timeout timeouts.
- **Fixtures:** session-, class- and function-scoped fixtures, per-worker accounts, yield
  teardown, `record_property`, and fixtures that fail.
- **Execution:** pytest-xdist (`-n auto`) and round-robin sharding with `--shard I/N`.

### Chaos: flaky and randomly failing tests

Random faults are injected only into tests in [tests/chaos/](tests/chaos) and the `flaky` test in
[test_resilience.py](tests/api/test_resilience.py). Each attempt re-rolls, so results vary from
run to run.

| Marker | Reruns | Typical faults | Typical Observer outcome |
| --- | --- | --- | --- |
| `flaky` | 2 | slow API, payment 503, failing class fixture setup and fixture teardown | flaky, sometimes failed or broken |
| `unstable` | none | recommendations 503, report export past the pytest-timeout limit, search latency spike, a canary that unexpectedly passes | sometimes failed or timed out |

Every injected fault is recorded as a `chaos` user property on the test report. Controls:

- `CHAOS=off` disables all faults.
- `CHAOS_RATE=<n>` multiplies the fault probabilities (default `1`; `3` makes most chaos tests fail).

### Verifying a run

pytest exits non-zero whenever chaos strikes, so automation uses
[scripts/verify_run.py](scripts/verify_run.py) to tell intentional chaos from real breakage. Each
session writes its outcomes, including reruns, to `test-results/results.json` (change the path with
`--acme-results`).

```bash
uv run pytest --collect-only -q > planned-tests.txt   # optional: plan
uv run pytest -n auto                                  # run
uv run python scripts/verify_run.py --results test-results/results.json --planned planned-tests.txt
```

It fails when a test without the `flaky` or `unstable` marker fails, errors, needs a rerun or
unexpectedly passes; when a planned test is missing or reported by two shards; or when collection
fails. Skips and expected failures are fine. Options:

- `--results` (repeatable): one results file per shard.
- `--strict`: also rejects chaos outcomes (use with `CHAOS=off`).
- `--observer-api <url>`: also waits until Observer's run (from `--run-id` or
  `STANTERPRISE_RUN_ID`) has every reported test and nothing still running.

A Markdown summary is written to `GITHUB_STEP_SUMMARY` when that variable is set.
Run its unit tests with `uv run pytest scripts -q`.

## Reporting to Observer

Reporting is opt-in: pass `--observer` or set `STANTERPRISE_ENABLED=true`. Without it the plugin
stays loaded but sends nothing, and the `observer` fixture is a no-op.

```bash
STANTERPRISE_GRPC_ADDRESS=grpc.observer.rocks:443 \
STANTERPRISE_INGESTION_AUTH_KEY=... \
STANTERPRISE_META_MARKER=my-experiment \
uv run pytest -n auto --observer
```

| Variable | Purpose |
| --- | --- |
| `STANTERPRISE_ENABLED` | `true` to report (same as `--observer`) |
| `STANTERPRISE_INGESTION_AUTH_KEY` | Ingestion key (32+ printable ASCII characters); never commit it |
| `STANTERPRISE_GRPC_ADDRESS` | Target `host:port` (plugin default `localhost:50051`; the demo instance is `grpc.observer.rocks:443`) |
| `STANTERPRISE_GRPC_TLS` | TLS, on by default; `false` for a plaintext local Observer |
| `STANTERPRISE_RUN_ID` | Share one ID across shards to combine them into one run |
| `STANTERPRISE_RUN_NAME` | Run display name |
| `STANTERPRISE_PROJECT` | Project name (set to `acme-shop` in [pyproject.toml](pyproject.toml)) |
| `STANTERPRISE_META_MARKER` | Observer run markers: comma-separated `key=value` pairs or standalone names, e.g. `nightly,suite=lifelike` |
| `STANTERPRISE_META_<KEY>` | Run metadata (`<key>=value`) |
| `STANTERPRISE_DEBUG` | `true` to also write every outgoing message to `observer-debug.jsonl` |

See the pytest-observer README for every option and its `--observer-*` flag.

### The plugin dependency

Until pytest-observer is on PyPI, [pyproject.toml](pyproject.toml) installs it as an editable path
dependency from `../pytest-observer`. After the release, remove the `[tool.uv.sources]` entry
(and the `betterproto` constraint if the release no longer needs it), then run `uv lock`.

### Known pytest-observer gaps

- Reruns from pytest-rerunfailures arrive as separate reports with an unknown status, under the
  same test case ID and retry index 0, so Observer does not yet show them as flaky attempts.
  [scripts/verify_run.py](scripts/verify_run.py) reads reruns from `results.json` instead.
- There is no attachment API.
- The plugin logs no delivery-complete line, so the verifier asks the Observer API instead.

## GitHub Actions

Repository secrets:

- `PYTEST_OBSERVER_TOKEN`: a read-only token for `stanterprise/pytest-observer`. While that repo is
  private, every workflow checks it out next to this one. Pull requests from forks do not get the
  secret.
- `STANTERPRISE_INGESTION_AUTH_KEY`: the demo instance's ingestion key.

Workflows:

- **Lifelike suite** ([lifelike.yml](.github/workflows/lifelike.yml)): scheduled runs use 3 shards
  with chaos on and report to Observer with `COMMIT` and `WORKFLOW_URL` metadata. Manual dispatch can
  change the shard count, chaos, chaos rate, pytest arguments and whether to report. Each shard
  runs with `-n auto`. Shards share one run ID derived from the workflow run ID, so **Re-run failed
  jobs** adds the re-run shards to the same Observer run. The verify job combines the shard results
  and checks delivery. Schedules run only from the default branch.
- **CI** ([ci.yml](.github/workflows/ci.yml)): pull requests and pushes to `master`.

### Observer markers

All shards of a run send the same markers, because only the first run start sets them.

| Workflow | Markers |
| --- | --- |
| Lifelike suite | `demo-lifelike`, `observer_demo`, `suite=lifelike`, `language=python`, `framework=pytest`, `source=github-actions`, `trigger=schedule` or `workflow_dispatch`, `branch=<name>`, `chaos=on` or `off`, `chaos-rate=<n>` |
