import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"
DEFAULT_URL = "postgresql://bank:bank@localhost:5432/bank"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_URL)


def make_pool(url: str | None = None, max_size: int = 20) -> ConnectionPool:
    """連線池。每個 request / thread 從池裡借一條連線，用完歸還。"""
    return ConnectionPool(
        url or database_url(),
        min_size=1,
        max_size=max_size,
        kwargs={"row_factory": dict_row},
        open=True,
    )


def reset_schema(url: str | None = None) -> None:
    """清空並重建 schema（開發／測試用，會刪光資料）。"""
    with psycopg.connect(url or database_url(), autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(SCHEMA_PATH.read_text())


if __name__ == "__main__":
    reset_schema()
    print(f"schema applied to {database_url()}")
