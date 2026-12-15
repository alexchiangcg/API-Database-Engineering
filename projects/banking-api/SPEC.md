# Banking API — 規格

> 原 repo 的 Banking API 只有一行：「Transactions and consistency」。以下是自訂的最小規格。

## 目標

用最小的範圍，把**交易（transaction）與一致性**做到「有測試證明」：

- 轉帳是原子的：扣款、入帳、紀錄，要嘛全成功、要嘛全不發生
- 併發下不掉錢、不透支、不死結
- 客戶端重試不會重複扣款（冪等）

## 刻意不做

登入／JWT（下一個專案 Authentication API 再加）、多幣別、利息、分頁、ORM、migration 工具。

## 資料模型（`db/schema.sql`）

| 表 | 用途 |
|---|---|
| `accounts` | 帳戶與目前餘額。`CHECK (is_system OR balance >= 0)` 是最後防線 |
| `transfers` | 每筆轉帳一列，`idempotency_key UNIQUE` |
| `ledger_entries` | 複式記帳分錄，每筆 transfer 兩列：`-amount`、`+amount` |

- 金額一律為 `BIGINT`，單位是「分」，不使用浮點數。
- `id = 1` 是系統帳戶，代表外部資金。**存款 = 從系統帳戶轉入**，所以只有一條寫入路徑。

## API

| Method | Path | 說明 | 成功 |
|---|---|---|---|
| POST | `/accounts` | `{"owner"}` 開戶 | 201 |
| GET | `/accounts/{id}` | 查帳戶與餘額 | 200 |
| GET | `/accounts/{id}/ledger` | 查分錄 | 200 |
| POST | `/accounts/{id}/deposits` | `{"amount"}` 存款，需 `Idempotency-Key` | 201 |
| POST | `/transfers` | `{"from_account_id","to_account_id","amount"}`，需 `Idempotency-Key` | 201 |

錯誤格式：`{"error": "<code>", "detail": "..."}`

| 狀況 | HTTP | `error` |
|---|---|---|
| 帳戶不存在（含系統帳戶） | 404 | `account_not_found` |
| 餘額不足 | 422 | `insufficient_funds` |
| 轉給自己 | 422 | `same_account` |
| 同 key、不同內容 | 409 | `idempotency_conflict` |
| 金額 ≤ 0、缺 header | 422 | FastAPI 驗證錯誤 |

同 key、同內容重送時，回 201 和**同一筆** transfer。

## 不變量（`tests/conftest.py::assert_books_balanced`）

1. 每個帳戶 `balance == SUM(ledger_entries.amount)`
2. 全系統（含系統帳戶）餘額總和 `== 0`
3. 每筆 transfer 剛好兩筆分錄，加總為 0

## 驗收：測試對照

| 測試 | 會抓到的錯誤寫法 |
|---|---|
| `test_api.py`（14 個） | 狀態碼、錯誤格式、失敗時留下殘留資料 |
| `test_concurrent_transfers_do_not_lose_updates` | 讀餘額 → Python 計算 → 寫回（lost update） |
| `test_concurrent_overdraw_is_prevented` | 檢查與扣款之間沒有上鎖（超扣） |
| `test_opposite_direction_transfers_do_not_deadlock` | 鎖帳戶的順序不固定 |
| `test_concurrent_requests_with_same_key_execute_once` | 沒有處理 idempotency key 的 UNIQUE 衝突 |

這些測試已經用「正確解法」和上面每一種錯誤寫法各跑過一次，確認正確的會過、錯誤的會被抓到。

## 怎麼跑

```bash
cd projects/banking-api
docker compose up -d --wait      # 啟動 PostgreSQL 17（含 bank 與 bank_test 兩個 DB）
uv sync                          # 安裝套件
uv run pytest -q                 # 跑測試
uv run pytest -q tests/test_api.py               # 只跑 HTTP 層
uv run pytest -q tests/test_concurrency.py -x    # 只跑併發，遇到第一個失敗就停

# 啟動 API 手動試玩（Swagger UI：http://localhost:8000/docs）
uv run python -m app.db          # 建立 bank 資料庫的 schema（會清空資料）
uv run uvicorn app.main:app --reload

# 直接進資料庫看
docker compose exec db psql -U bank -d bank_test
```

> 錯誤的實作在併發測試裡可能要等 deadlock 偵測或連線池逾時，一次會跑 1–3 分鐘，這是正常的。

## 你的練習

只要實作 `app/service.py` 的 `transfer()`。建議的順序：

1. 先讓 `tests/test_api.py` 全過（循序情況下的正確性）
2. 再跑 `tests/test_concurrency.py`。如果第 1 步用的是最直覺的寫法，這裡應該會失敗，這正是要練習的地方
3. 修到全部通過
4. 回到這份文件，把下面的設計筆記寫完

## 設計筆記（做完自己填）

- 「先 SELECT 餘額、在 Python 判斷、再 UPDATE」在併發下發生了什麼？
- `SELECT ... FOR UPDATE` 鎖了什麼？什麼時候釋放？
- 用 `UPDATE ... SET balance = balance - x WHERE balance >= x` 不加鎖也能防透支嗎？它和 `FOR UPDATE` 的取捨是什麼？
- A→B 與 B→A 為什麼會 deadlock？你怎麼解決的？
- 同 key 併發時，誰 INSERT 成功？另一個請求撞到 `UniqueViolation` 之後怎麼處理？
- PostgreSQL 預設的隔離等級是什麼？改成 `SERIALIZABLE` 會怎樣？需要多做什麼（提示：retry）？
