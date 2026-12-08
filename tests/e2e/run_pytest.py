"""Run the API's pytest suite against its own throwaway database, never at the same time as the browser suite.

    python run_pytest.py                 # whole suite
    python run_pytest.py tests/test_product_codes.py -x

pytest drops and recreates the schema of the database it uses, so it gets its own database ("t2", in the same
grozia-test-db container) instead of the browser suite's "t". The database is created if it is missing. Extra arguments
go to pytest (paths are relative to services/api).
"""
import os
import subprocess
import sys

from e2e_lock import suite_lock
from e2e_paths import API_DIR, API_PYTHON

DB = os.environ.get("TEST_DB_NAME", "t2")


def main() -> int:
    if DB in ("grozia", "t"):
        sys.exit(f'Refusing to run pytest on "{DB}": it would drop that database\'s schema.')
    exists = subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc",
                             f"SELECT 1 FROM pg_database WHERE datname = '{DB}'"], capture_output=True, text=True)
    if exists.returncode:
        sys.exit(f"The test DB container grozia-test-db is not running:\n{exists.stderr}")
    if exists.stdout.strip() != "1":
        subprocess.run(["docker", "exec", "grozia-test-db", "createdb", "-U", "t", DB], check=True)
    env = {**os.environ, "TEST_DB_NAME": DB, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([API_PYTHON, "-m", "pytest", *sys.argv[1:]], cwd=API_DIR, env=env).returncode


if __name__ == "__main__":
    with suite_lock("pytest"):
        sys.exit(main())
