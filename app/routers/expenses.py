from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.database import get_conn
from app.services import analysis, currency

router = APIRouter(tags=["budget"])


class ExpenseIn(BaseModel):
    amount: float = Field(gt=0)
    purpose: str = Field(min_length=1)
    currency: str = "TZS"  # TZS, USD, KES, EUR, ...
    spent_on: Optional[date] = None  # defaults to today


class LimitsIn(BaseModel):
    daily: Optional[float] = Field(default=None, gt=0)
    weekly: Optional[float] = Field(default=None, gt=0)
    income: Optional[float] = Field(default=None, gt=0)  # salary/earning in TZS
    income_period: str = "monthly"  # daily | weekly | monthly


@router.post("/expenses")
def add_expense(e: ExpenseIn):
    d = (e.spent_on or date.today()).isoformat()
    try:
        cur_code = currency.normalize(e.currency)
    except ValueError as err:
        raise HTTPException(422, str(err))
    tzs = currency.to_tzs(e.amount, cur_code)
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO expenses (amount, currency, amount_tzs, purpose, spent_on) VALUES (?,?,?,?,?)",
            (e.amount, cur_code, tzs, e.purpose.strip(), d),
        )
    return {"id": cur.lastrowid, "amount": e.amount, "currency": cur_code,
            "amount_tzs": tzs, "purpose": e.purpose, "spent_on": d}


@router.get("/expenses")
def list_expenses(limit: int = 100):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM expenses ORDER BY spent_on DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


@router.delete("/expenses/{expense_id}")
def delete_expense(expense_id: int):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM expenses WHERE id=?", (expense_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "Expense not found")
    return {"deleted": expense_id}


@router.put("/limits")
def set_limits(l: LimitsIn):
    with get_conn() as conn:
        if l.income is not None:
            factor = {"daily": 30, "weekly": 52 / 12, "monthly": 1}.get(l.income_period)
            if factor is None:
                raise HTTPException(422, "income_period must be daily, weekly or monthly")
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('monthly_income', ?)", (round(l.income * factor),))
            # new earnings => forget old manual limits so limits are recalculated automatically
            if l.daily is None:
                conn.execute("DELETE FROM settings WHERE key='daily'")
            if l.weekly is None:
                conn.execute("DELETE FROM settings WHERE key='weekly'")
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('income_input', ?)", (l.income,))
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('income_period', ?)",
                         (["daily", "weekly", "monthly"].index(l.income_period),))
        for k, v in (("daily", l.daily), ("weekly", l.weekly)):
            if v is not None:
                conn.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, v))
    return {"ok": True}


@router.get("/limits")
def get_limits():
    with get_conn() as conn:
        d = {r["key"]: r["value"] for r in conn.execute("SELECT * FROM settings")}
    if "income_period" in d:
        d["income_period"] = ["daily", "weekly", "monthly"][int(d["income_period"])]
    return d


@router.get("/status")
def get_status():
    return analysis.status()


@router.get("/summary")
def get_summary(days: int = 30):
    return analysis.summary(days)


@router.get("/advice")
def get_advice(days: int = 30):
    try:
        return analysis.advice(days)
    except RuntimeError as err:
        raise HTTPException(503, str(err))
