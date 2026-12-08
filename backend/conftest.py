import os
import sys
import types
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "test-only-secret-" + "0" * 32)
os.environ.setdefault("DATABASE_URL", "postgresql://lab:lab@127.0.0.1:1/lab")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")

sys.path.insert(0, str(Path(__file__).resolve().parent))

# psycopg_pool is not installed in this offline environment; tests fake all
# database access, so a minimal stub is enough to import src.database.
try:
    import psycopg_pool  # noqa: F401
except ModuleNotFoundError:
    stub = types.ModuleType("psycopg_pool")

    class ConnectionPool:  # noqa: D101
        def __init__(self, *args, **kwargs):
            pass

        def connection(self):
            raise RuntimeError("No database in the test environment")

        def open(self, wait=False):
            raise RuntimeError("No database in the test environment")

        def close(self):
            pass

    class PoolTimeout(Exception):  # noqa: D101
        pass

    stub.ConnectionPool = ConnectionPool
    stub.PoolTimeout = PoolTimeout
    sys.modules["psycopg_pool"] = stub
