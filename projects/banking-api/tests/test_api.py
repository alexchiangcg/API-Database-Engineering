"""HTTP 層行為：狀態碼、錯誤格式、冪等。全部循序執行，不涉及併發。"""

from tests.conftest import assert_books_balanced, balance_of


def post_transfer(client, frm, to, amount, key):
    return client.post(
        "/transfers",
        json={"from_account_id": frm, "to_account_id": to, "amount": amount},
        headers={"Idempotency-Key": key},
    )


def test_create_account_starts_at_zero(client):
    r = client.post("/accounts", json={"owner": "alice"})
    assert r.status_code == 201
    assert r.json()["balance"] == 0


def test_get_unknown_account_is_404(client):
    r = client.get("/accounts/999")
    assert r.status_code == 404
    assert r.json()["error"] == "account_not_found"


def test_system_account_is_hidden(client):
    assert client.get("/accounts/1").status_code == 404


def test_deposit_increases_balance_and_writes_ledger(client, pool):
    acc = client.post("/accounts", json={"owner": "alice"}).json()["id"]
    r = client.post(f"/accounts/{acc}/deposits", json={"amount": 500}, headers={"Idempotency-Key": "d1"})
    assert r.status_code == 201
    assert client.get(f"/accounts/{acc}").json()["balance"] == 500
    ledger = client.get(f"/accounts/{acc}/ledger").json()
    assert [e["amount"] for e in ledger] == [500]
    assert_books_balanced(pool)


def test_transfer_moves_money(client, pool, make_funded_account):
    a = make_funded_account("alice", 1000)
    b = make_funded_account("bob")
    r = post_transfer(client, a, b, 300, "t1")
    assert r.status_code == 201
    body = r.json()
    assert (body["from_account_id"], body["to_account_id"], body["amount"]) == (a, b, 300)
    assert balance_of(pool, a) == 700
    assert balance_of(pool, b) == 300
    assert_books_balanced(pool)


def test_transfer_insufficient_funds_changes_nothing(client, pool, make_funded_account):
    a = make_funded_account("alice", 100)
    b = make_funded_account("bob")
    r = post_transfer(client, a, b, 101, "t1")
    assert r.status_code == 422
    assert r.json()["error"] == "insufficient_funds"
    assert balance_of(pool, a) == 100
    assert balance_of(pool, b) == 0
    with pool.connection() as conn:
        # 只有開戶存款那一筆，失敗的轉帳不能留下任何紀錄
        assert conn.execute("SELECT COUNT(*) AS n FROM transfers").fetchone()["n"] == 1
    assert_books_balanced(pool)


def test_transfer_entire_balance_is_allowed(client, pool, make_funded_account):
    a = make_funded_account("alice", 100)
    b = make_funded_account("bob")
    assert post_transfer(client, a, b, 100, "t1").status_code == 201
    assert balance_of(pool, a) == 0


def test_transfer_to_same_account_is_422(client, make_funded_account):
    a = make_funded_account("alice", 100)
    r = post_transfer(client, a, a, 10, "t1")
    assert r.status_code == 422
    assert r.json()["error"] == "same_account"


def test_transfer_to_unknown_account_is_404(client, pool, make_funded_account):
    a = make_funded_account("alice", 100)
    r = post_transfer(client, a, 999, 10, "t1")
    assert r.status_code == 404
    assert balance_of(pool, a) == 100


def test_transfer_from_system_account_is_rejected(client, make_funded_account):
    b = make_funded_account("bob")
    assert post_transfer(client, 1, b, 10, "t1").status_code == 404


def test_non_positive_amount_is_422(client, make_funded_account):
    a = make_funded_account("alice", 100)
    b = make_funded_account("bob")
    assert post_transfer(client, a, b, 0, "t1").status_code == 422
    assert post_transfer(client, a, b, -5, "t2").status_code == 422


def test_missing_idempotency_key_is_422(client, make_funded_account):
    a = make_funded_account("alice", 100)
    b = make_funded_account("bob")
    r = client.post("/transfers", json={"from_account_id": a, "to_account_id": b, "amount": 1})
    assert r.status_code == 422


def test_replay_with_same_key_returns_same_transfer_and_moves_money_once(client, pool, make_funded_account):
    a = make_funded_account("alice", 1000)
    b = make_funded_account("bob")
    first = post_transfer(client, a, b, 300, "same-key")
    second = post_transfer(client, a, b, 300, "same-key")
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert balance_of(pool, a) == 700
    assert_books_balanced(pool)


def test_same_key_with_different_body_is_409(client, pool, make_funded_account):
    a = make_funded_account("alice", 1000)
    b = make_funded_account("bob")
    assert post_transfer(client, a, b, 300, "k").status_code == 201
    r = post_transfer(client, a, b, 999, "k")
    assert r.status_code == 409
    assert r.json()["error"] == "idempotency_conflict"
    assert balance_of(pool, a) == 700
