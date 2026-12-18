import os
import tempfile

# One throw-away SQLite file for the whole API test session (set before api.db is imported).
_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test_api.db"
