from datetime import date, timedelta
from typing import Optional

from app.services import supabase_client as sb
from app.services.together_ import ask_ai

SYSTEM = """You are a personal budget coach for a person living in Tanzania. All money is in Tanzanian Shillings (TZS, TSh).
Local context you must use:
- Typical costs: daladala/bus 400-1,500; bajaji (tuk-tuk) 2,000-6,000 per trip; boda boda 1,000-4,000; street/home breakfast (chai, chapati, maandazi, mandazi) 500-2,000; cafe breakfast 3,000-8,000; lunch at local mgahawa (ugali/wali + beans/fish) 2,000-5,000; bottled water 500-1,000 per 1.5L; mobile data bundles and airtime are common costs; M-Pesa / Tigo Pesa / Airtel Money withdrawal fees add up; electricity is LUKU (prepaid); monthly rent is the largest cost for many.
- Think in TZS. 1,000 TZS is small money; never treat amounts in thousands like they are dollars.
- Be realistic about local alternatives (daladala instead of bajaji, buying at the local market (sokoni) instead of supermarkets, cooking at home, sharing a bajaji, walking short distances, buying water in bulk).
Rules:
- The app has ALREADY computed the daily and weekly limits and tells you whether the data is reliable. Use those exact numbers; NEVER invent different limits.
- If data covers only 1-3 days, say clearly the advice is preliminary and the user should keep recording.
- Do not claim monthly savings you cannot support from the data.
- Keep it short: max 7 bullets. Include: the daily limit, the weekly limit, the biggest categories with their TZS amounts and %, and 2-3 specific Tanzania-appropriate tips. Write in simple English.
"""


def _round500(x: float) -> int:
    return int(max(500, round(x / 500) * 500))


def get_settings(access_token: str) -> dict:
    rows = sb.select(
        "user_settings",
        access_token,
        params={"select": "daily,weekly,monthly_income,income_input,income_period", "limit": "1"},
    )
    return rows[0] if rows else {}


def _fetch_expenses(access_token: str, start: date, end: Optional[date] = None) -> list[dict]:
    params: list[tuple[str, str]] = [
        ("select", "spent_on,purpose,amount_tzs"),
        ("spent_on", f"gte.{start.isoformat()}"),
        ("order", "spent_on.asc"),
    ]
    if end is not None:
        params.append(("spent_on", f"lte.{end.isoformat()}"))
    return sb.select("expenses", access_token, params=params)  # type: ignore[arg-type]


def summary(access_token: str, days: int = 30) -> dict:
    today = date.today()
    start = today - timedelta(days=days - 1)
    rows = _fetch_expenses(access_token, start)
    limits = get_settings(access_token)

    per_day: dict[str, float] = {}
    per_purpose: dict[str, float] = {}
    for r in rows:
        amt = float(r["amount_tzs"])
        per_day[r["spent_on"]] = per_day.get(r["spent_on"], 0.0) + amt
        k = r["purpose"].lower()
        per_purpose[k] = per_purpose.get(k, 0.0) + amt
    total = sum(per_day.values())

    tracked_days = 0
    avg_daily = 0.0
    if per_day:
        first = date.fromisoformat(min(per_day))
        tracked_days = max(1, (today - first).days + 1)
        avg_daily = total / tracked_days

    income = limits.get("monthly_income")
    manual_daily = limits.get("daily")
    manual_weekly = limits.get("weekly")
    suggested_daily = None
    basis = None
    if manual_daily is not None:
        suggested_daily, basis = round(manual_daily), "your own daily limit"
    elif income:
        suggested_daily, basis = _round500(income * 0.8 / 30), "80% of your monthly income (20% saved)"
    elif per_day:
        suggested_daily = _round500(avg_daily * (0.9 if tracked_days >= 7 else 1.0))
        basis = "your actual average daily spending" + (" minus 10%" if tracked_days >= 7 else " (too little data to cut yet)")
    suggested_weekly = round(manual_weekly) if manual_weekly is not None else (suggested_daily * 7 if suggested_daily is not None else None)

    week_start = (today - timedelta(days=6)).isoformat()
    return {
        "currency": "TZS",
        "days_tracked": tracked_days,
        "reliability": "low (under 4 days of data)" if tracked_days < 4 else "medium" if tracked_days < 14 else "good",
        "total": round(total),
        "avg_per_tracked_day": round(avg_daily),
        "last_7_days": round(sum(v for d, v in per_day.items() if d >= week_start)),
        "today": round(per_day.get(today.isoformat(), 0)),
        "per_day": {d: round(v) for d, v in per_day.items()},
        "per_purpose": {k: round(v) for k, v in sorted(per_purpose.items(), key=lambda x: -x[1])},
        "monthly_income": round(income) if income is not None else None,
        "suggested_daily_limit": suggested_daily,
        "suggested_weekly_limit": suggested_weekly,
        "limit_basis": basis,
    }


def advice(access_token: str, days: int = 30) -> dict:
    s = summary(access_token, days)
    if not s["per_day"]:
        return {"advice": "No expenses recorded yet. Add some first.", "summary": s}
    prompt = (
        "My spending data (all in TZS):\n"
        f"- Days tracked: {s['days_tracked']} (data reliability: {s['reliability']})\n"
        f"- Total: {s['total']:,}; average per tracked day: {s['avg_per_tracked_day']:,}; last 7 days: {s['last_7_days']:,}; today: {s['today']:,}\n"
        f"- By purpose: {s['per_purpose']}\n"
        f"- Daily totals: {s['per_day']}\n"
        f"- Monthly income: {s['monthly_income'] or 'not provided'}\n"
        f"- DAILY LIMIT to use: {s['suggested_daily_limit']:,} TZS; WEEKLY LIMIT to use: {s['suggested_weekly_limit']:,} TZS (basis: {s['limit_basis']})\n"
        "Give me short advice to control spending per day and per week."
    )
    return {"advice": ask_ai(prompt, SYSTEM), "summary": s}


def _level(spent: float, limit: Optional[float]):
    if limit is None:
        return "none", 0
    if limit <= 0:
        return ("over", 100) if spent > 0 else ("warn", 100)
    pct = round(spent / limit * 100)
    return ("over" if pct > 100 else "warn" if pct >= 80 else "ok"), pct


def status(access_token: str) -> dict:
    """Live monitoring: spending today / this week / this month vs limits."""
    today = date.today()
    week_start = today - timedelta(days=today.weekday())  # Monday
    month_start = today.replace(day=1)
    earliest = min(week_start, month_start)
    rows = _fetch_expenses(access_token, earliest, today)

    today_iso = today.isoformat()
    week_iso = week_start.isoformat()
    month_iso = month_start.isoformat()
    spent = {"daily": 0.0, "weekly": 0.0, "monthly": 0.0}
    for r in rows:
        d = r["spent_on"]
        amt = float(r["amount_tzs"])
        if d == today_iso:
            spent["daily"] += amt
        if d >= week_iso:
            spent["weekly"] += amt
        if d >= month_iso:
            spent["monthly"] += amt

    s = summary(access_token, 30)
    settings = get_settings(access_token)
    manual_daily = settings.get("daily")
    auto = bool(s["monthly_income"]) and manual_daily is None
    base_daily = s["suggested_daily_limit"]
    if auto:
        nxt = month_start.replace(year=month_start.year + (month_start.month == 12), month=month_start.month % 12 + 1)
        days_left = (nxt - today).days
        spendable = s["monthly_income"] * 0.8
        spent_before_today = spent["monthly"] - spent["daily"]
        base_daily = _round500(spendable / (nxt - month_start).days)
        s["suggested_daily_limit"] = max(0, round((spendable - spent_before_today) / days_left))
        s["suggested_weekly_limit"] = base_daily * 7
        s["limit_basis"] = (
            f"auto: 80% of your monthly earnings ({round(spendable):,} TZS) spread over the month = "
            f"{base_daily:,} TZS/day; today's limit adjusts to what is left for the remaining {days_left} days"
        )

    limits = {
        "daily": s["suggested_daily_limit"],
        "weekly": s["suggested_weekly_limit"],
        "monthly": s["monthly_income"],
    }
    out, alerts = {}, []
    names = {"daily": "today", "weekly": "this week", "monthly": "this month"}
    for k in ("daily", "weekly", "monthly"):
        lvl, pct = _level(spent[k], limits[k])
        out[k] = {
            "spent": round(spent[k]),
            "limit": limits[k],
            "percent": pct,
            "level": lvl,
            "remaining": round(limits[k] - spent[k]) if limits[k] is not None else None,
        }
        if lvl == "over":
            alerts.append({"level": "over", "message": f"You went over your limit {names[k]} by {round(spent[k] - limits[k]):,} TZS."})
        elif lvl == "warn":
            if limits[k] == 0:
                alerts.append({"level": "warn", "message": f"Your spendable limit {names[k]} is 0 TZS — try not to spend more."})
            else:
                alerts.append({"level": "warn", "message": f"You have used {pct}% of your limit {names[k]}."})

    nxt_month = month_start.replace(year=month_start.year + (month_start.month == 12), month=month_start.month % 12 + 1)
    days_in_month = (nxt_month - month_start).days
    projected = spent["monthly"] / today.day * days_in_month
    if limits["monthly"] and projected > limits["monthly"] and out["monthly"]["level"] != "over":
        alerts.append({"level": "warn", "message": f"At this pace you will spend about {round(projected):,} TZS this month, above your income."})
    return {
        "status": out,
        "alerts": alerts,
        "auto_limits": auto,
        "base_daily": base_daily,
        "projected_month": round(projected),
        "limit_basis": s["limit_basis"],
        "per_purpose": s["per_purpose"],
        "reliability": s["reliability"],
    }
