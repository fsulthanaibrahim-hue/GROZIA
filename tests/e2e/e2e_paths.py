"""Paths for the browser suite, relative to this repository (no machine-specific paths in the tests).

API_DIR     services/api: the seeds import the app from here and run Alembic in it.
API_PYTHON  the Python that has the API's requirements (used to run the seeds). Set GROZIA_API_PYTHON if it is not the
            `python` on PATH; the browser tests themselves run in the Playwright environment.
"""
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
API_DIR = str(REPO / "services" / "api")
API_PYTHON = os.environ.get("GROZIA_API_PYTHON") or shutil.which("python") or sys.executable
