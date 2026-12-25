"""Shekel value of a charge billed in another currency.

Rates are the ECB's daily reference rates, through Frankfurter (free, no key). Only the currency and
the date are sent. The bank's own rate differs a little, so the result is an estimate."""

from datetime import date
from decimal import Decimal
from functools import lru_cache

import httpx
from israeli_finance_scrapers.utils import normalize_currency

URL = "https://api.frankfurter.dev/v1"


@lru_cache(maxsize=2000)
def ils_rate(currency: str, day: date) -> Decimal:
    """Shekels per unit of currency on day (or the last business day before it). Raises when
    there is no rate: a foreign amount is never stored as if it were shekels."""
    try:
        r = httpx.get(
            f"{URL}/{day}",
            params={"base": currency, "symbols": "ILS"},
            timeout=15,
            follow_redirects=True,
        )
        r.raise_for_status()
        rate = Decimal(str(r.json()["rates"]["ILS"]))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, ArithmeticError) as e:
        raise RuntimeError(f"no {currency} exchange rate for {day} ({type(e).__name__})") from None
    if rate <= 0:
        raise RuntimeError(f"no {currency} exchange rate for {day}")
    return rate


def foreign(currency: str | None) -> str | None:
    """The ISO code when currency (a code or a symbol) isn't the shekel; None when it is."""
    code = normalize_currency(currency, default=None if currency else "ILS")
    return None if code == "ILS" else code or currency


def to_ils(amount: Decimal, currency: str | None, day: date) -> Decimal:
    code = foreign(currency)
    if not code or not amount:
        return amount
    return (amount * ils_rate(code, min(day, date.today()))).quantize(Decimal("0.01"))
