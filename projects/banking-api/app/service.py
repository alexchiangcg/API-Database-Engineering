"""業務邏輯層：所有跟錢有關的規則都在這裡，API 層只負責 HTTP 轉換。

你要實作的只有 `transfer()`。其他函式是寫好的範例，可以參考 psycopg 的用法。
"""

from psycopg_pool import ConnectionPool

SYSTEM_ACCOUNT_ID = 1  # schema.sql 裡預先建立的系統帳戶


class AccountNotFound(Exception):
    def __init__(self, account_id: int):
        super().__init__(f"account {account_id} not found")
        self.account_id = account_id


class InsufficientFunds(Exception):
    def __init__(self, account_id: int):
        super().__init__(f"account {account_id} has insufficient funds")
        self.account_id = account_id


class SameAccount(Exception):
    def __init__(self):
        super().__init__("cannot transfer to the same account")


class IdempotencyConflict(Exception):
    def __init__(self, key: str):
        super().__init__(f"idempotency key {key!r} was already used with a different request")
        self.key = key


# ---------------------------------------------------------------- 範例（已完成）


def create_account(pool: ConnectionPool, owner: str) -> dict:
    # `with pool.connection()` 區塊正常結束時自動 COMMIT，丟出例外時自動 ROLLBACK
    with pool.connection() as conn:
        return conn.execute(
            "INSERT INTO accounts (owner) VALUES (%s) RETURNING id, owner, balance",
            (owner,),
        ).fetchone()


def get_account(pool: ConnectionPool, account_id: int) -> dict:
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT id, owner, balance FROM accounts WHERE id = %s AND NOT is_system",
            (account_id,),
        ).fetchone()
    if row is None:
        raise AccountNotFound(account_id)
    return row


def list_ledger(pool: ConnectionPool, account_id: int) -> list[dict]:
    get_account(pool, account_id)  # 不存在就丟 AccountNotFound
    with pool.connection() as conn:
        return conn.execute(
            """
            SELECT id, transfer_id, amount, created_at
            FROM ledger_entries
            WHERE account_id = %s
            ORDER BY id
            """,
            (account_id,),
        ).fetchall()


def deposit(pool: ConnectionPool, account_id: int, amount: int, idempotency_key: str) -> dict:
    """存款 = 從系統帳戶轉入。所以只要 transfer() 做對，存款就對。"""
    get_account(pool, account_id)
    return transfer(pool, SYSTEM_ACCOUNT_ID, account_id, amount, idempotency_key)


# ---------------------------------------------------------------- 練習（由你實作）


def transfer(
    pool: ConnectionPool,
    from_account_id: int,
    to_account_id: int,
    amount: int,
    idempotency_key: str,
) -> dict:
    """從 from 轉 amount 到 to，回傳 transfer 紀錄：
    {"id", "from_account_id", "to_account_id", "amount", "created_at"}

    必須滿足（tests/ 會逐條驗證）：
      1. 原子性：扣款、入帳、transfers 一筆、ledger_entries 兩筆，要嘛全成功、要嘛全不發生
      2. 一般帳戶餘額永遠不得為負 → 不夠就丟 InsufficientFunds
      3. from == to → SameAccount；任一帳戶不存在 → AccountNotFound
      4. 冪等：同一個 idempotency_key 再送一次，回傳「同一筆」transfer，錢不能再動
         同 key 但 from/to/amount 不同 → IdempotencyConflict
      5. 併發安全：100 個 thread 同時轉帳，不能少算、不能超扣、不能死結（deadlock）

    動手前先想清楚這幾題（答案寫在 SPEC.md 的「設計筆記」裡）：
      - 「先 SELECT 餘額、在 Python 判斷、再 UPDATE」在併發下會發生什麼事？
      - SELECT ... FOR UPDATE 鎖了什麼？鎖什麼時候釋放？
      - A→B 和 B→A 同時發生，兩邊都先鎖自己的 from 帳戶，會怎樣？怎麼避免？
      - 兩個請求帶同一個 idempotency_key 同時進來，誰先 INSERT 成功？
        另一個撞到 UNIQUE 違反（psycopg.errors.UniqueViolation）之後該怎麼辦？
    """
    raise NotImplementedError("這是你的練習：實作 transfer()")
