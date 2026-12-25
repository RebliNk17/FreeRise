"""The "מנויים" screen: what renews on its own, what it costs a year, and what went up."""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from freerise.forecast.next_cycle import CADENCE_MONTHS, add_months
from freerise.forecast.recurring import CADENCE_BANDS, CENT
from freerise.models import Account, Category, RecurringItem, Transaction
from freerise.sync.fx import foreign
from freerise.view import counted

YEAR = timedelta(days=365)
LOOKBACK = timedelta(days=800)  # two yearly charges, to compare them
RARE = ("semiannual", "annual")
LATE_DAYS = 10  # this long after the longest usual gap: not charged anymore
FORGET_DAYS = 120  # ...and this long: gone from the screen too

# A category is the best hint to what a charge is. Services renew until cancelled, whatever the
# amount; in the others a steady amount says membership (a gym, a streaming site).
SERVICES = {"דיגיטל", "תקשורת", "RiseUp"}
MEMBERSHIPS = {"ספורט", "פנאי", "קניות"}
UNSORTED = {"כללי", None}  # says nothing: only on a card, a bank's standing order is rarely one
HINT = re.compile(r"מנוי|שנתי|חידוש|subscr|renew|member|premium|prime|annual|yearly", re.IGNORECASE)

Kind = Literal["subscription", "bill"]


@dataclass(frozen=True)
class Charge:
    """A merchant's charges on one day."""

    date: date
    amount: Decimal  # shekels, positive
    price: Decimal  # in the currency the merchant charges in
    currency: str
    count: int = 1


@dataclass(frozen=True)
class PriceRise:
    old: Decimal
    new: Decimal
    currency: str
    since: date  # the first charge at the new price
    extra: Decimal  # shekels a charge


@dataclass
class Subscription:
    id: int
    merchant_key: str
    label: str
    kind: Kind
    category_name: str | None
    cadence: str
    status: str  # pending|confirmed
    amount: Decimal  # one charge
    estimated: bool  # it changes from bill to bill: the past year's average
    yearly: Decimal
    last_date: date
    next_date: date  # may have just passed: it's late
    account_id: int | None
    stopped: bool  # not charged lately: cancelled, or moved to a card we don't see
    rise: PriceRise | None  # the latest one, if it's from the past year
    rise_yearly: Decimal  # what it adds a year


def charges(session: Session, keys: set[str], after: date) -> dict[str, list[Charge]]:
    """Each merchant's completed charges after `after`, oldest first."""
    days: dict[str, dict[date, Charge]] = defaultdict(dict)
    for key, d, amount, original, currency in session.execute(
        select(
            Transaction.merchant_key,
            Transaction.date,
            -Transaction.amount,
            func.abs(Transaction.original_amount),
            Transaction.original_currency,
        )
        .join(Account, Account.id == Transaction.account_id)
        .where(
            counted(),
            Transaction.merchant_key.in_(keys),
            Transaction.amount < 0,
            Transaction.status == "completed",
            or_(Transaction.installment_total.is_(None), Transaction.installment_total <= 1),
            Transaction.date > after,
        )
        .order_by(Transaction.date, Transaction.id)
    ):
        code = foreign(currency)
        price, code = (original, code) if code and original else (amount, "ILS")
        same = days[key].get(d)
        days[key][d] = (
            replace(same, amount=same.amount + amount, count=same.count + 1)
            if same
            else Charge(d, amount, price, code)
        )
    return {k: list(v.values()) for k, v in days.items()}


def price_rise(occ: list[Charge], steady: int = 2) -> PriceRise | None:
    """The latest rise: the same price `steady` times in a row, then a higher one. Bills that
    change every time (electricity, water) never match. Compared in the merchant's currency: a
    weaker shekel isn't a price rise."""
    i = len(occ) - 1
    while i > 0 and occ[i - 1].price == occ[-1].price:
        i -= 1
    if i < steady:
        return None
    new, seen = occ[-1], occ[i - steady :]
    if any(c.count > 1 or c.currency != new.currency for c in seen):
        return None  # two plans on one day, or another currency: can't tell what changed
    if len({c.price for c in seen[:steady]}) > 1:
        return None
    old = seen[0].price
    extra = (new.amount * (1 - old / new.price)).quantize(CENT)
    if new.price < old * Decimal("1.03") or extra < 3:
        return None
    return PriceRise(old, new.price, new.currency, occ[i].date, extra)


def _same_price(occ: list[Charge]) -> bool:
    """Two purchases a year apart in one shop prove little, unless they cost the same."""
    if len(occ) < 2 or occ[0].currency != occ[1].currency:
        return False
    lo, hi = sorted(c.price for c in occ)
    return hi <= lo * Decimal("1.03")


def kind_of(
    r: RecurringItem, category: str | None, group: str | None, on_card: bool, occ: list[Charge]
) -> Kind | None:
    """None: savings deposits, and what the app only guesses repeats (a monthly haircut)."""
    if group == "savings":
        return None
    if category in SERVICES or "מנוי" in (category or ""):
        return "subscription"
    if (
        (category in MEMBERSHIPS or (category in UNSORTED and on_card))
        and r.amount_kind == "fixed"
        and (r.cadence not in RARE or HINT.search(r.label) or _same_price(occ[-2:]))
    ):
        return "subscription"
    # Otherwise what the forecast expects too: confirmed, or filed under a fixed category.
    return "bill" if r.status == "confirmed" or group == "fixed" else None


def subscriptions(session: Session, today: date) -> list[Subscription]:
    """Subscriptions and the other fixed charges, the most expensive a year first."""
    rows = session.execute(
        select(RecurringItem, Category.name, Category.group, Account.kind)
        .outerjoin(Category, Category.id == RecurringItem.category_id)
        .outerjoin(Account, Account.id == RecurringItem.account_id)
        .where(
            RecurringItem.direction == "expense",
            RecurringItem.status != "dismissed",
            or_(Account.id.is_(None), counted()),
        )
    ).all()
    occ_of = charges(session, {r.merchant_key for r, *_ in rows}, today - LOOKBACK)
    out = []
    for r, category, group, account_kind in rows:
        occ = occ_of.get(r.merchant_key, [])
        kind = kind_of(r, category, group, account_kind == "card", occ)
        if kind is None:
            continue
        last_date = max([r.last_date, *(c.date for c in occ[-1:])])
        late = (today - last_date).days - CADENCE_BANDS[r.cadence][1]
        if late > FORGET_DAYS:
            continue
        rare, a_year = r.cadence in RARE, Decimal(12) / CADENCE_MONTHS[r.cadence]
        # A yearly charge has one before it to compare with, not two.
        rise = price_rise(occ, 1 if rare else 2)
        if rise and rise.since <= today - YEAR:
            rise = None
        past_year = [c.amount for c in occ if c.date > today - YEAR]
        estimated = False
        if r.user_defined or not occ:
            amount = r.expected_amount
        elif rise or rare:  # detection's median still lags behind
            amount = occ[-1].amount
        elif r.amount_kind == "variable" and past_year:
            amount = sum(past_year, Decimal(0)) / len(past_year)
            estimated = True
        else:
            amount = r.expected_amount
        out.append(
            Subscription(
                id=r.id,
                merchant_key=r.merchant_key,
                label=r.label,
                kind=kind,
                category_name=category,
                cadence=r.cadence,
                status=r.status,
                amount=amount.quantize(CENT),
                estimated=estimated,
                yearly=(amount * a_year).quantize(CENT),
                last_date=last_date,
                next_date=add_months(last_date, CADENCE_MONTHS[r.cadence]),
                account_id=r.account_id,
                stopped=late > LATE_DAYS,
                rise=rise,
                rise_yearly=(rise.extra * a_year).quantize(CENT) if rise else Decimal(0),
            )
        )
    return sorted(out, key=lambda x: (-x.yearly, x.label))
