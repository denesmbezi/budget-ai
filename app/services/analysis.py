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


def _level(spent: float, limit):
    if not limit:
        return "none", 0
    pct = round(spent / limit * 100)
    return ("over" if pct > 100 else "warn" if pct >= 80 else "ok"), pct


def status() -> dict:
    """Live monitoring: spending today / this week / this month vs limits."""
    today = date.today()
    week_start = today - timedelta(days=today.weekday())  # Monday
    month_start = today.replace(day=1)
    with get_conn() as conn:
        def spent_since(d):
            return conn.execute("SELECT COALESCE(SUM(amount_tzs),0) FROM expenses WHERE spent_on >= ? AND spent_on <= ?",
                                (d.isoformat(), today.isoformat())).fetchone()[0]
        spent = {"daily": spent_since(today), "weekly": spent_since(week_start), "monthly": spent_since(month_start)}
    s = summary(30)
    with get_conn() as conn:
        manual_daily = conn.execute("SELECT value FROM settings WHERE key='daily'").fetchone()
    auto = bool(s["monthly_income"]) and not manual_daily
    base_daily = s["suggested_daily_limit"]
    if auto:
        # Adaptive limit: what is left of this month's spendable money (80% of income)
        # divided by the days left (including today). Overspending yesterday shrinks today's limit.
        nxt = month_start.replace(year=month_start.year + (month_start.month == 12), month=month_start.month % 12 + 1)
        days_left = (nxt - today).days
        spendable = s["monthly_income"] * 0.8
        spent_before_today = spent["monthly"] - spent["daily"]
        base_daily = _round500(spendable / (nxt - month_start).days)
        s["suggested_daily_limit"] = max(0, round((spendable - spent_before_today) / days_left))
        s["suggested_weekly_limit"] = base_daily * 7
        s["limit_basis"] = (f"auto: 80% of your monthly earnings ({round(spendable):,} TZS) spread over the month = "
                            f"{base_daily:,} TZS/day; today's limit adjusts to what is left for the remaining {days_left} days")
    limits = {"daily": s["suggested_daily_limit"], "weekly": s["suggested_weekly_limit"],
              "monthly": s["monthly_income"]}
    out, alerts = {}, []
    names = {"daily": "today", "weekly": "this week", "monthly": "this month"}
    for k in ("daily", "weekly", "monthly"):
        lvl, pct = _level(spent[k], limits[k])
        out[k] = {"spent": round(spent[k]), "limit": limits[k], "percent": pct, "level": lvl,
                  "remaining": round(limits[k] - spent[k]) if limits[k] else None}
        if lvl == "over":
            alerts.append({"level": "over", "message": f"You went over your limit {names[k]} by {round(spent[k]-limits[k]):,} TZS."})
        elif lvl == "warn":
            alerts.append({"level": "warn", "message": f"You have used {pct}% of your limit {names[k]}."})
    # month projection
    days_in_month = (month_start.replace(month=month_start.month % 12 + 1, day=1) if month_start.month < 12
                     else month_start.replace(year=month_start.year + 1, month=1, day=1)) - month_start
    projected = spent["monthly"] / today.day * days_in_month.days
    if limits["monthly"] and projected > limits["monthly"] and out["monthly"]["level"] != "over":
        alerts.append({"level": "warn", "message": f"At this pace you will spend about {round(projected):,} TZS this month, above your income."})
    return {"status": out, "alerts": alerts, "auto_limits": auto, "base_daily": base_daily, "projected_month": round(projected),
            "limit_basis": s["limit_basis"], "per_purpose": s["per_purpose"], "reliability": s["reliability"]}
