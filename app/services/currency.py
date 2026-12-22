import os

# Approximate TZS per 1 unit. Override any in .env, e.g. USD_TZS=2650
DEFAULT_RATES = {
    "TZS": 1.0, "USD": 2600.0, "EUR": 2900.0, "GBP": 3400.0,
    "KES": 20.0, "UGX": 0.70, "RWF": 1.9, "CNY": 360.0, "AED": 710.0,
}
ALIASES = {"TSH": "TZS", "TSHS": "TZS", "/=": "TZS", "$": "USD", "KSH": "KES", "SH": "TZS"}


def normalize(code: str) -> str:
    c = (code or "TZS").strip().upper()
    c = ALIASES.get(c, c)
    if c not in DEFAULT_RATES:
        raise ValueError(f"Unsupported currency '{code}'. Supported: {', '.join(DEFAULT_RATES)}")
    return c


def to_tzs(amount: float, currency: str) -> float:
    c = normalize(currency)
    rate = float(os.getenv(f"{c}_TZS", DEFAULT_RATES[c]))
    return round(amount * rate, 2)
