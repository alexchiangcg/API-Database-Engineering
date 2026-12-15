from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from app import service
from app.db import make_pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = make_pool()
    yield
    app.state.pool.close()


app = FastAPI(title="Banking API", lifespan=lifespan)


def get_pool(request: Request) -> ConnectionPool:
    return request.app.state.pool


Pool = Annotated[ConnectionPool, Depends(get_pool)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=255)]


# ---------------------------------------------------------------- schemas


class AccountIn(BaseModel):
    owner: str = Field(min_length=1, max_length=100)


class AccountOut(BaseModel):
    id: int
    owner: str
    balance: int


class DepositIn(BaseModel):
    amount: int = Field(gt=0)


class TransferIn(BaseModel):
    from_account_id: int
    to_account_id: int
    amount: int = Field(gt=0)


class TransferOut(BaseModel):
    id: int
    from_account_id: int
    to_account_id: int
    amount: int
    created_at: datetime


class LedgerEntryOut(BaseModel):
    id: int
    transfer_id: int
    amount: int
    created_at: datetime


# ---------------------------------------------------------------- errors → HTTP


def _error(status: int, code: str, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "detail": str(exc)})


@app.exception_handler(service.AccountNotFound)
def _not_found(_: Request, exc: service.AccountNotFound):
    return _error(404, "account_not_found", exc)


@app.exception_handler(service.InsufficientFunds)
def _insufficient(_: Request, exc: service.InsufficientFunds):
    return _error(422, "insufficient_funds", exc)


@app.exception_handler(service.SameAccount)
def _same_account(_: Request, exc: service.SameAccount):
    return _error(422, "same_account", exc)


@app.exception_handler(service.IdempotencyConflict)
def _idem_conflict(_: Request, exc: service.IdempotencyConflict):
    return _error(409, "idempotency_conflict", exc)


# ---------------------------------------------------------------- routes
# 注意這些都是 `def` 不是 `async def`：psycopg 同步連線會阻塞，
# FastAPI 會把 def 路由丟到 threadpool 跑，不會卡住 event loop。


@app.post("/accounts", status_code=201, response_model=AccountOut)
def create_account(body: AccountIn, pool: Pool):
    return service.create_account(pool, body.owner)


@app.get("/accounts/{account_id}", response_model=AccountOut)
def get_account(account_id: int, pool: Pool):
    return service.get_account(pool, account_id)


@app.get("/accounts/{account_id}/ledger", response_model=list[LedgerEntryOut])
def list_ledger(account_id: int, pool: Pool):
    return service.list_ledger(pool, account_id)


@app.post("/accounts/{account_id}/deposits", status_code=201, response_model=TransferOut)
def deposit(account_id: int, body: DepositIn, key: IdempotencyKey, pool: Pool):
    return service.deposit(pool, account_id, body.amount, key)


@app.post("/transfers", status_code=201, response_model=TransferOut)
def transfer(body: TransferIn, key: IdempotencyKey, pool: Pool):
    # 系統帳戶只供 deposit 內部使用，不能從 API 直接轉出（否則等於印鈔）
    for account_id in (body.from_account_id, body.to_account_id):
        if account_id == service.SYSTEM_ACCOUNT_ID:
            raise service.AccountNotFound(account_id)
    return service.transfer(pool, body.from_account_id, body.to_account_id, body.amount, key)
