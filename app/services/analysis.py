from datetime import date, timedelta

from app.database import get_conn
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


def summary(days: int = 30) -> dict:
    today = date.today()
    start = (today - timedelta(days=days - 1)).isoformat()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT spent_on, purpose, amount_tzs FROM expenses WHERE spent_on >= ? ORDER BY spent_on",
            (start,),
        ).fetchall()
        limits = {r["key"]: r["value"] for r in conn.execute("SELECT * FROM settings")}
    per_day, per_purpose = {}, {}
    for r in rows:
        per_day[r["spent_on"]] = per_day.get(r["spent_on"], 0) + r["amount_tzs"]
        k = r["purpose"].lower()
        per_purpose[k] = per_purpose.get(k, 0) + r["amount_tzs"]
    total = sum(per_day.values())

    tracked_days = 0
    avg_daily = 0.0
    if per_day:
        first = date.fromisoformat(min(per_day))
        tracked_days = (today - first).days + 1
        avg_daily = total / tracked_days

    # Suggested limits computed from real data (not by the AI)
    income = limits.get("monthly_income")
    suggested_daily = None
    basis = None
    if limits.get("daily"):
        suggested_daily, basis = limits["daily"], "your own daily limit"
    elif income:
        suggested_daily, basis = _round500(income * 0.8 / 30), "80% of your monthly income (20% saved)"
    elif per_day:
        suggested_daily = _round500(avg_daily * (0.9 if tracked_days >= 7 else 1.0))
        basis = "your actual average daily spending" + (" minus 10%" if tracked_days >= 7 else " (too little data to cut yet)")
    suggested_weekly = limits.get("weekly") or (suggested_daily * 7 if suggested_daily else None)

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
        "monthly_income": income,
        "suggested_daily_limit": suggested_daily,
        "suggested_weekly_limit": suggested_weekly,
        "limit_basis": basis,
    }


def advice(days: int = 30) -> dict:
    s = summary(days)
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
