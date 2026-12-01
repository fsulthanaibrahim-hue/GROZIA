"""Entry point kept so `uvicorn main:app` (the local start command) keeps working. The application is app/main.py."""
from app.main import app  # noqa: F401
