from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routers.auth import get_current_user
from app.services import analysis, currency, supabase_client as sb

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


def _sb_http_error(err: sb.SupabaseError) -> HTTPException:
    code = err.status_code if err.status_code in (400, 401, 403, 404, 409, 422, 502, 503) else 500
    return HTTPException(code, err.message)


@router.post("/expenses")
def add_expense(e: ExpenseIn, user: dict = Depends(get_current_user)):
    d = (e.spent_on or date.today()).isoformat()
    try:
        cur_code = currency.normalize(e.currency)
    except ValueError as err:
        raise HTTPException(422, str(err))
    tzs = currency.to_tzs(e.amount, cur_code)
    try:
        rows = sb.insert(
            "expenses",
            user["access_token"],
            {
                "user_id": user["id"],
                "amount": e.amount,
                "currency": cur_code,
                "amount_tzs": tzs,
                "purpose": e.purpose.strip(),
                "spent_on": d,
            },
        )
    except sb.SupabaseError as err:
        raise _sb_http_error(err)
    return rows[0] if rows else {
        "amount": e.amount,
        "currency": cur_code,
        "amount_tzs": tzs,
        "purpose": e.purpose.strip(),
        "spent_on": d,
    }


@router.get("/expenses")
def list_expenses(limit: int = 100, user: dict = Depends(get_current_user)):
    safe_limit = max(1, min(limit, 500))
    try:
        return sb.select(
            "expenses",
            user["access_token"],
            params={
                "select": "id,amount,currency,amount_tzs,purpose,spent_on,created_at",
                "order": "spent_on.desc,id.desc",
                "limit": str(safe_limit),
            },
        )
    except sb.SupabaseError as err:
        raise _sb_http_error(err)


@router.delete("/expenses/{expense_id}")
def delete_expense(expense_id: int, user: dict = Depends(get_current_user)):
    try:
        deleted = sb.delete(
            "expenses",
            user["access_token"],
            params={"id": f"eq.{expense_id}", "user_id": f"eq.{user['id']}"},
        )
    except sb.SupabaseError as err:
        raise _sb_http_error(err)
    if not deleted:
        raise HTTPException(404, "Expense not found")
    return {"deleted": expense_id}


@router.put("/limits")
def set_limits(l: LimitsIn, user: dict = Depends(get_current_user)):
    try:
        existing = analysis.get_settings(user["access_token"])
    except sb.SupabaseError as err:
        raise _sb_http_error(err)

    row = {
        "user_id": user["id"],
        "daily": existing.get("daily"),
        "weekly": existing.get("weekly"),
        "monthly_income": existing.get("monthly_income"),
        "income_input": existing.get("income_input"),
        "income_period": existing.get("income_period"),
    }

    if l.income is not None:
        factor = {"daily": 30, "weekly": 52 / 12, "monthly": 1}.get(l.income_period)
        if factor is None:
            raise HTTPException(422, "income_period must be daily, weekly or monthly")
        row["monthly_income"] = round(l.income * factor)
        row["income_input"] = l.income
        row["income_period"] = l.income_period
        # New earnings => clear old manual limits unless explicitly set in this request
        if l.daily is None:
            row["daily"] = None
        if l.weekly is None:
            row["weekly"] = None

    if l.daily is not None:
        row["daily"] = l.daily
    if l.weekly is not None:
        row["weekly"] = l.weekly

    try:
        saved = sb.upsert("user_settings", user["access_token"], row, on_conflict="user_id")
    except sb.SupabaseError as err:
        raise _sb_http_error(err)
    return saved[0] if saved else row


@router.get("/limits")
def get_limits(user: dict = Depends(get_current_user)):
    try:
        return analysis.get_settings(user["access_token"])
    except sb.SupabaseError as err:
        raise _sb_http_error(err)


@router.get("/status")
def get_status(user: dict = Depends(get_current_user)):
    try:
        return analysis.status(user["access_token"])
    except sb.SupabaseError as err:
        raise _sb_http_error(err)


@router.get("/summary")
def get_summary(days: int = 30, user: dict = Depends(get_current_user)):
    try:
        return analysis.summary(user["access_token"], days)
    except sb.SupabaseError as err:
        raise _sb_http_error(err)


@router.get("/advice")
def get_advice(days: int = 30, user: dict = Depends(get_current_user)):
    try:
        return analysis.advice(user["access_token"], days)
    except sb.SupabaseError as err:
        raise _sb_http_error(err)
    except RuntimeError as err:
        raise HTTPException(503, str(err))
