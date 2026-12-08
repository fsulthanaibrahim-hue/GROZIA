"""One lock for everything that uses the throwaway test DB container (grozia-test-db): the browser suite restarts the
container in some scripts and reseeds it before each script, and pytest drops and recreates its schema. Running both at
once produces false failures ("the database system is starting up"). Both runners take this lock; a second run stops
with a clear message instead of waiting."""
import contextlib
import os
import sys
from pathlib import Path

LOCK = Path(__file__).resolve().parent / "out" / ".test-db.lock"


@contextlib.contextmanager
def suite_lock(what: str):
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        held = LOCK.read_text(encoding="utf-8", errors="replace").strip()
        sys.exit(f"Another test run holds the test DB ({held}). Wait for it to finish. If no run is active (for example after "
                 f"a crash), delete {LOCK}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"{what}, pid {os.getpid()}")
    try:
        yield
    finally:
        LOCK.unlink(missing_ok=True)
