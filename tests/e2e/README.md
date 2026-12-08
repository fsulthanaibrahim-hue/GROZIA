# GROZIA browser test suite (end to end)

Playwright scripts that drive the real web app in Chromium against an **isolated** stack: a throwaway PostgreSQL
container, the API on port 8001, and a production build of the web app on port 3001. They never use the live app
(ports 3000 / 8000) or the live database (port 5433).

Each `e2e_*.py` script is one area (billing, shifts, credit, codes, inventory, vendors, damage, robot assistant…). The
runner seeds a fresh throwaway database before every script, so scripts do not depend on each other.

## 1. One-time setup

Run from the repository root unless a step says otherwise.

```sh
# a throwaway database (the seeds refuse any other port/database)
docker run -d --name grozia-test-db -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t -e POSTGRES_DB=t \
    -p 127.0.0.1:55439:5432 postgres:15-alpine

# a Python environment with Playwright for the browser scripts
python -m venv tests/e2e/.venv
tests/e2e/.venv/Scripts/python -m pip install playwright qrcode pillow   # macOS/Linux: tests/e2e/.venv/bin/python
tests/e2e/.venv/Scripts/python -m playwright install chromium
```

The seeds run with the Python that has the API's requirements (`services/api/requirements.txt`): the `python` on PATH,
or set `GROZIA_API_PYTHON`.

## 2. Start the isolated stack (two terminals)

**API on :8001**, pointed at the throwaway DB. SMTP points at a local port where nothing listens unless a test starts
its own fake mail server, so no real email can be sent; no AI key, so the built-in answers are used.

```sh
cd services/api
DB_HOST=127.0.0.1 DB_PORT=55439 DB_USER=t DB_PASSWORD=t DB_NAME=t \
SECRET_KEY=isolated-e2e-test-secret-key-0123456789abcdef \
SMTP_HOST=127.0.0.1 SMTP_PORT=2525 SMTP_USERNAME= SMTP_PASSWORD= SMTP_FROM_EMAIL=grozia@e2e.local \
SMTP_FROM_NAME="GROZIA Supermarket" SMTP_USE_TLS=false SMTP_USE_SSL=false ANTHROPIC_API_KEY= \
python -m uvicorn app.main:app --port 8001
```

**Web on :3001**, built against the test API. `API_URL` is read at build time; without it the build would call the
live API on :8000. Build from a copy of `apps/web` (or a separate checkout), so the live app's `.next` folder is not
overwritten:

```sh
cd <copy of apps/web>
npm ci
API_URL=http://127.0.0.1:8001 npx next build --webpack
grep -c 127.0.0.1:8001 .next/routes-manifest.json     # must be at least 1
npx next start -p 3001
```

## 3. Run

From `tests/e2e`, with the Playwright Python (`GROZIA_PLAYWRIGHT_PYTHON`, or run the runner with it):

```sh
cd tests/e2e
.venv/Scripts/python run_e2e.py                       # the whole suite (about an hour)
.venv/Scripts/python run_e2e.py e2e_shift.py e2e_v1.py  # chosen scripts

python run_pytest.py                                  # the API's pytest suite (never at the same time, see below)
python run_pytest.py tests/test_product_codes.py -x   # arguments go to pytest
```

`e2e_robot3d.py` needs a real GPU: the runner starts it through `run_gpu.py` (Chromium with `--enable-gpu
--use-angle=d3d11 --ignore-gpu-blocklist`). Without hardware WebGL the app correctly shows the 2D robot instead, which
`e2e_robot2d.py` covers.

### How a result is judged

A script passes only if **all** hold: exit code 0, no `FAIL` line, its `N problem(s)` summary is 0, no Python
traceback, no timeout, and it reported something (a `PASS` line or a `0 problem(s)` summary). The exit code alone is not
trusted (some scripts print problems and still exit 0). Logs go to `out/logs/<script>.txt`, a summary to
`out/results-<time>.txt`; screenshots to `shots_*` / `out/<script>/` (all ignored by Git).

### Never run pytest and the browser suite together

Some browser scripts restart the test DB container (`e2e_a1`, `e2e_auto`, `e2e_codes2`, `e2e_m1`, `e2e_multi`,
`e2e_v1`), and pytest drops and recreates its database's schema. Running both at once gives false failures ("the
database system is starting up"). `run_e2e.py` and `run_pytest.py` share a lock (`out/.test-db.lock`) and refuse to
start while the other runs. pytest uses its own database `t2` in the same container (created if missing).

## 4. Files

| File | What it is |
|---|---|
| `run_e2e.py` | the runner (seeds, runs, classifies, writes logs and a summary) |
| `run_pytest.py` | the API pytest suite on database `t2`, under the same lock |
| `e2e_lock.py`, `e2e_paths.py` | the shared lock; repo-relative paths (no machine-specific paths in the tests) |
| `fake_camera.py` | makes `out/qr_bread.mjpeg`, the fake camera feed (a QR code of product 3) used by `e2e_codes` and `e2e_cashier`; needs `qrcode` and `pillow` |
| `known_warnings.py`, `test_known_warnings.py` | recognises only three.js's Program Info Log console warning whose every line is the exact Direct3D notice X4122 (double-precision rounding) or X4008 (floating point division by zero), both from three.js's own PMREMGGXConvolution shader on Windows/ANGLE; any console error, other code or text, or mixed log still fails. Run `python test_known_warnings.py` (6 tests). Residual risk: the text does not name the shader, so after a three.js upgrade rerun `e2e_robot3d` and re-check the full log |
| `grozia_e2e.py` | helpers for the current Billing screen (search box, bill panel, payment methods, Complete bill, customer lookup) |
| `seed_cashier.py`, `seed_testdb.py`, `seed_expiry.py` | seeds for the throwaway DB; each refuses to run unless the database is 127.0.0.1:55439 / `t` |
| `run_gpu.py` | runs a script with Chromium on the GPU (for the 3D robot) |
| `verify_d.py` | layout checks for the pre-Phase UI fixes D1–D5 (bottom spacing, Godown actions column, last cost, Billing links and cards). It uses the data `e2e_godown_value.py` leaves behind, so run it straight after that script, without reseeding: `run_e2e.py e2e_godown_value.py` then `.venv/Scripts/python verify_d.py` |
| `retired/` | scripts for earlier versions of the assistant button, kept for reference and not run (see `retired/README.md`) |

## 5. Writing or updating a script

- Use the helpers in `grozia_e2e.py` for Billing instead of copying selectors.
- Keep assertions on the real outcome (what the page says **and** what PostgreSQL holds). When the UI changes, update
  the locator, not the expectation; a changed business rule needs the test changed to the new rule, never removed.
- A deliberately provoked error (for example a refused save) must be allowed only for that one request, so any other
  4xx/5xx still fails the script.
