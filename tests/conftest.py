import os
import tempfile

# tests must never touch the real database
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"