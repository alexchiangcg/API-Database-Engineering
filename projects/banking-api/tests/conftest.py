import os

TEST_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://bank:bank@localhost:5432/bank_test")
os.environ["DATABASE_URL"] = TEST_URL  # 必須在 import app 之前設定

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import service  # noqa: E402
from app.db import make_pool, reset_schema  # noqa: E402
from app.main import app, get_pool  # noqa: E402


@pytest.fixture
def pool():
    reset_schema(TEST_URL)  # 每個測試都從乾淨的資料庫開始
    p = make_pool(TEST_URL, max_size=20)
    yield p
    p.close()


@pytest.fixture
def client(pool):
    app.dependency_overrides[get_pool] = lambda: pool
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def make_funded_account(pool):
    counter = iter(range(1_000_000))

    def _make(owner: str, balance: int = 0) -> int:
        account_id = service.create_account(pool, owner)["id"]
        if balance:
            service.deposit(pool, account_id, balance, f"seed-{owner}-{next(counter)}")
        return account_id

    return _make


def balance_of(pool, account_id: int) -> int:
    with pool.connection() as conn:
        return conn.execute("SELECT balance FROM accounts WHERE id = %s", (account_id,)).fetchone()["balance"]


def assert_books_balanced(pool) -> None:
    """複式記帳的兩條不變量，任何時刻都必須成立。"""
    with pool.connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.balance, COALESCE(SUM(l.amount), 0) AS ledger_sum
            FROM accounts a
            LEFT JOIN ledger_entries l ON l.account_id = a.id
            GROUP BY a.id
            """
        ).fetchall()
        # 1. 每個帳戶的餘額 == 該帳戶所有分錄加總
        for r in rows:
            assert r["balance"] == r["ledger_sum"], f"account {r['id']}: balance != ledger"
        # 2. 全系統（含系統帳戶）總和為 0：錢不會憑空產生或消失
        assert sum(r["balance"] for r in rows) == 0
        # 3. 每筆 transfer 剛好兩筆分錄，且加總為 0
        bad = conn.execute(
            """
            SELECT t.id FROM transfers t
            LEFT JOIN ledger_entries l ON l.transfer_id = t.id
            GROUP BY t.id
            HAVING COUNT(l.id) <> 2 OR SUM(l.amount) <> 0
            """
        ).fetchall()
        assert bad == [], f"transfers with broken entries: {bad}"
