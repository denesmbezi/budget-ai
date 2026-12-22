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
    monthly_income: Optional[float] = Field(default=None, gt=0)  # in TZS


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
        for k, v in (("daily", l.daily), ("weekly", l.weekly), ("monthly_income", l.monthly_income)):
            if v is not None:
                conn.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, v))
    return {"ok": True}


@router.get("/summary")
def get_summary(days: int = 30):
    return analysis.summary(days)


@router.get("/advice")
def get_advice(days: int = 30):
    return analysis.advice(days)
