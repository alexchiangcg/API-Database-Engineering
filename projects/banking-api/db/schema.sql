-- 金額一律用 BIGINT 存「最小貨幣單位」（例如分），不用 FLOAT / NUMERIC 以免浮點誤差

CREATE TABLE accounts (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner       TEXT        NOT NULL,
    balance     BIGINT      NOT NULL DEFAULT 0,
    is_system   BOOLEAN     NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- 最後一道防線：一般帳戶不得為負（系統帳戶代表外部資金來源，可為負）
    CONSTRAINT balance_non_negative CHECK (is_system OR balance >= 0)
);

CREATE TABLE transfers (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    idempotency_key  TEXT        NOT NULL UNIQUE,
    from_account_id  BIGINT      NOT NULL REFERENCES accounts (id),
    to_account_id    BIGINT      NOT NULL REFERENCES accounts (id),
    amount           BIGINT      NOT NULL CHECK (amount > 0),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT different_accounts CHECK (from_account_id <> to_account_id)
);

-- 複式記帳：每筆 transfer 產生兩筆分錄（-amount 給轉出方、+amount 給轉入方）
CREATE TABLE ledger_entries (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transfer_id  BIGINT      NOT NULL REFERENCES transfers (id),
    account_id   BIGINT      NOT NULL REFERENCES accounts (id),
    amount       BIGINT      NOT NULL CHECK (amount <> 0),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ledger_entries_account_idx ON ledger_entries (account_id, id);

-- id = 1 的系統帳戶：存款 = 從系統帳戶轉入
INSERT INTO accounts (owner, is_system) VALUES ('SYSTEM', true);
