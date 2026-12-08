"""Run the GROZIA browser suite on the ISOLATED test stack, one script at a time, each on a freshly seeded throwaway DB.

    python run_e2e.py                      # every e2e_*.py
    python run_e2e.py e2e_shift.py e2e_v1.py

A script counts as passed only if ALL of these hold (an exit code alone is not trusted):
  exit code 0; no "FAIL" line; its "N problem(s)" summary says 0; no Python traceback; no timeout; at least one
  "PASS" line or an explicit "0 problem(s)" summary.
Logs: out/logs/<script>.txt; summary: out/results-<time>.txt. Exit code 1 if any script did not pass.

Safety: only the throwaway DB (127.0.0.1:55439, db "t") is ever seeded (the seeds refuse anything else); the web app must
be the test build on :3001 that calls the test API on :8001 (checked before the run); a lock file stops a second run
and the pytest wrapper (run_pytest.py) from running at the same time (some scripts restart the test DB container).
"""
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from e2e_lock import suite_lock
from e2e_paths import API_DIR, API_PYTHON

sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # results contain ₹; the Windows console default cannot print it

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
LOGS = OUT / "logs"
BASE = "http://localhost:3001"
PLAYWRIGHT_PYTHON = os.environ.get("GROZIA_PLAYWRIGHT_PYTHON") or sys.executable
TIMEOUT = 2400
# scripts that take an output folder as their first argument
NEEDS_OUT_DIR = {"e2e_robot3d.py", "e2e_robot2d.py"}
# WebGL scripts: Chromium must use the GPU (headless software rendering correctly falls back to the 2D robot)
NEEDS_GPU = {"e2e_robot3d.py"}


def seed_for(path: Path) -> str:
    head = path.read_text(encoding="utf-8")[:600]
    return "seed_testdb.py" if "seed_testdb" in head else "seed_cashier.py"


def classify(out: str, code: int) -> tuple[bool, str]:
    lines = out.splitlines()
    passes = sum(1 for ln in lines if ln.startswith("PASS"))
    fails = sum(1 for ln in lines if ln.startswith("FAIL"))
    m = [int(x) for x in re.findall(r"^\s*(?:\d+ passed, )?(\d+) problem\(s\)", out, re.M)]
    problems = m[-1] if m else None
    reasons = []
    if out.startswith("TIMEOUT"):
        reasons.append("timeout")
    if code != 0:
        reasons.append(f"exit {code}")
    if fails:
        reasons.append(f"{fails} FAIL line(s)")
    if problems:
        reasons.append(f"{problems} problem(s)")
    if "Traceback (most recent call last)" in out:
        reasons.append("traceback")
    if not passes and problems is None:
        reasons.append("no PASS line and no problem summary: the script did not report")
    return not reasons, f"PASS lines {passes}, FAIL lines {fails}, problems {problems if problems is not None else '-'}" + (
        f" -> {', '.join(reasons)}" if reasons else "")


def preflight() -> None:
    try:
        urllib.request.urlopen(f"{BASE}/login", timeout=60).read(1)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"The test web app is not answering on {BASE} ({e}). See README.md: start the isolated stack first.")
    r = subprocess.run([API_PYTHON, str(HERE / "seed_testdb.py")], cwd=API_DIR, capture_output=True, text=True, timeout=300)
    if r.returncode:
        sys.exit(f"Seeding the throwaway DB failed:\n{r.stdout}{r.stderr}")
    # the seeded test login works through :3001 only if that web app talks to the test API and the test DB
    req = urllib.request.Request(f"{BASE}/api/login", data=b'{"email":"owner@e2e.local","password":"password123"}',
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=60)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{BASE} does not accept the seeded test login ({e}): it is not connected to the throwaway DB. Stopping.")


def main() -> int:
    scripts = sys.argv[1:] or sorted(p.name for p in HERE.glob("e2e_*.py") if p.name not in ("e2e_paths.py", "e2e_lock.py"))
    LOGS.mkdir(parents=True, exist_ok=True)
    preflight()
    results = []
    for name in scripts:
        path = HERE / name
        seed = subprocess.run([API_PYTHON, str(HERE / seed_for(path))], cwd=API_DIR, capture_output=True, text=True, timeout=300)
        if seed.returncode:
            out, code = f"SEED FAILED\n{seed.stdout}{seed.stderr}", 3
        else:
            args = [str(OUT / name.removesuffix(".py"))] if name in NEEDS_OUT_DIR else []
            cmd = [PLAYWRIGHT_PYTHON] + ([str(HERE / "run_gpu.py")] if name in NEEDS_GPU else []) + [str(path), *args]
            t0 = time.time()
            try:
                r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, timeout=TIMEOUT, encoding="utf-8", errors="replace",
                                   env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                out, code = r.stdout + r.stderr, r.returncode
            except subprocess.TimeoutExpired:
                out, code = f"TIMEOUT after {TIMEOUT} s", 2
        (LOGS / f"{name}.txt").write_text(out, encoding="utf-8")
        ok, detail = classify(out, code)
        results.append((name, ok, detail))
        print(f"{'OK ' if ok else 'BAD'} {name}: {detail}", flush=True)
        if not ok:
            for ln in [x for x in out.splitlines() if x.startswith(("FAIL", " - "))][:6]:
                print("      ", ln[:300], flush=True)
    good = sum(1 for _, ok, _ in results if ok)
    summary = f"{good} of {len(results)} scripts passed"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (OUT / f"results-{stamp}.txt").write_text("\n".join(f"{'OK ' if ok else 'BAD'} {n}: {d}" for n, ok, d in results) + f"\n\n{summary}\n",
                                               encoding="utf-8")
    print("\nSUMMARY:", summary, flush=True)
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    with suite_lock("browser suite"):
        sys.exit(main())
