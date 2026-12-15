"""併發測試：直接用多個 thread 打 service 層，每個 thread 從連線池拿自己的連線，
等同於多個請求同時進到資料庫。這是這個專案的重點。"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from app import service
from tests.conftest import assert_books_balanced, balance_of

WORKERS = 20


def run_concurrently(fn, n):
    """同時執行 fn(i)，i = 0..n-1。回傳每次的結果或例外。"""

    def safe(i):
        try:
            return fn(i)
        except Exception as e:  # noqa: BLE001 — 測試要收集所有結果再判斷
            return e

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        return list(ex.map(safe, range(n)))


def unexpected(results, allowed=()):
    return [r for r in results if isinstance(r, Exception) and not isinstance(r, allowed)]


def test_concurrent_transfers_do_not_lose_updates(pool, make_funded_account):
    """100 筆同時 A→B 各 100 元：A 應剛好歸零、B 剛好 10000。
    「讀餘額 → Python 算 → 寫回」的寫法會在這裡掉錢（lost update）。"""
    a = make_funded_account("alice", 10_000)
    b = make_funded_account("bob")

    results = run_concurrently(lambda i: service.transfer(pool, a, b, 100, f"t-{i}"), 100)

    assert unexpected(results) == []
    assert balance_of(pool, a) == 0
    assert balance_of(pool, b) == 10_000
    assert_books_balanced(pool)


def test_concurrent_overdraw_is_prevented(pool, make_funded_account):
    """150 筆同時各扣 100，但 A 只有 10000：剛好 100 筆成功、50 筆餘額不足，絕不透支。"""
    a = make_funded_account("alice", 10_000)
    b = make_funded_account("bob")

    results = run_concurrently(lambda i: service.transfer(pool, a, b, 100, f"t-{i}"), 150)

    assert unexpected(results, allowed=(service.InsufficientFunds,)) == []
    assert sum(isinstance(r, service.InsufficientFunds) for r in results) == 50
    assert balance_of(pool, a) == 0
    assert balance_of(pool, b) == 10_000
    assert_books_balanced(pool)


def test_opposite_direction_transfers_do_not_deadlock(pool, make_funded_account):
    """A→B 與 B→A 同時大量發生。鎖的順序不一致會觸發 PostgreSQL 的 deadlock 偵測，
    其中一方收到 DeadlockDetected 而失敗。全部都必須成功。"""
    a = make_funded_account("alice", 1_000)
    b = make_funded_account("bob", 1_000)

    def work(i):
        frm, to = (a, b) if i % 2 == 0 else (b, a)
        return service.transfer(pool, frm, to, 10, f"t-{i}")

    results = run_concurrently(work, 200)

    assert unexpected(results) == []
    assert balance_of(pool, a) == 1_000
    assert balance_of(pool, b) == 1_000
    assert_books_balanced(pool)


@pytest.mark.parametrize("attempt", range(3))  # 跑三輪，降低「剛好沒撞到」的機率
def test_concurrent_requests_with_same_key_execute_once(pool, make_funded_account, attempt):
    """同一個 idempotency key 被 20 個請求同時送進來（例如客戶端瘋狂重試）：
    只能扣一次錢，而且每個請求都拿到同一筆 transfer。"""
    a = make_funded_account("alice", 1_000)
    b = make_funded_account("bob")

    results = run_concurrently(lambda i: service.transfer(pool, a, b, 100, "dup-key"), 20)

    assert unexpected(results) == []
    assert len({r["id"] for r in results}) == 1
    assert balance_of(pool, a) == 900
    assert_books_balanced(pool)
