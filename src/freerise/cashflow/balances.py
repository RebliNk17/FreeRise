"""Bank balances and upcoming card charges, shared by the plan API and the insights engine."""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from freerise.accounts import latest_balances
from freerise.cashflow.cycles import Cycle
from freerise.config import get_settings
from freerise.models import Account, Transaction
from freerise.view import counted


@dataclass
class Balances:
    bank_total: Decimal | None  # None when no bank balance is known
    banks: list[tuple[Account, Decimal | None, datetime | None]]  # non-excluded bank accounts
    upcoming_card_charges: Decimal  # positive
    # Per card, on the same basis as the total: (account, upcoming charge (credit < 0), as_of).
    cards: list[tuple[Account, Decimal, datetime | None]]


def _next_bills(
    session: Session, account_ids: list[int], today: date | None = None
) -> dict[int, tuple[Account, Decimal, datetime | None]]:
    """Max reports all the credit in use, later installments included, not the coming bill. For
    those cards: the charges due on the nearest charge day still ahead, plus pending ones.
    Cards without a dated charge ahead are left out (the reported balance is all there is)."""
    if not account_ids:
        return {}
    today = today or datetime.now(ZoneInfo(get_settings().tz)).date()
    rows = session.execute(
        select(
            Transaction.account_id,
            Transaction.processed_date,
            Transaction.status,
            func.sum(Transaction.amount),
        )
        .where(
            Transaction.account_id.in_(account_ids),
            or_(Transaction.status == "pending", Transaction.processed_date >= today),
        )
        .group_by(Transaction.account_id, Transaction.processed_date, Transaction.status)
    ).all()
    out = {}
    for aid in account_ids:
        mine = [(d, st, x) for a, d, st, x in rows if a == aid]
        day = min((d for d, st, _ in mine if st == "completed"), default=None)
        if day is None:
            continue
        due = -sum((x for d, st, x in mine if st == "pending" or d == day), Decimal(0))
        when = datetime.combine(day, time(), ZoneInfo(get_settings().tz))
        out[aid] = (session.get(Account, aid), due, when)
    return out


def balances(session: Session, cycle: Cycle, today: date | None = None) -> Balances:
    latest = latest_balances().subquery()
    rows = session.execute(
        select(Account, latest.c.balance, latest.c.as_of)
        .options(joinedload(Account.credential))
        .outerjoin(latest, latest.c.account_id == Account.id)
        .where(counted())
        .order_by(Account.id)
    ).all()
    banks = [(a, b, t) for a, b, t in rows if a.kind == "bank"]
    known = [b for _, b, _ in banks if b is not None]
    cards = [(a, b, t) for a, b, t in rows if a.kind == "card"]
    if any(b is not None for _, b, _ in cards):
        bills = _next_bills(
            session, [a.id for a, _, _ in cards if a.credential.provider == "max"], today
        )
        per_card = [bills.get(a.id) or (a, -(b or Decimal(0)), t) for a, b, t in cards]
    else:  # no card balance from the provider: this cycle's card charges so far
        spent = dict(
            session.execute(
                select(Transaction.account_id, func.sum(Transaction.amount))
                .join(Account, Account.id == Transaction.account_id)
                .where(
                    Account.kind == "card",
                    counted(),
                    Transaction.amount < 0,
                    Transaction.date >= cycle.start,
                    Transaction.date <= cycle.end,
                )
                .group_by(Transaction.account_id)
            ).all()
        )
        per_card = [(a, -Decimal(spent.get(a.id, 0)), None) for a, _, _ in cards]
    # a card in credit lowers the total; credit overall is nothing to pay, not a charge
    upcoming = max(sum((c for _, c, _ in per_card), Decimal(0)), Decimal(0))
    return Balances(sum(known, Decimal(0)) if known else None, banks, upcoming, per_card)
