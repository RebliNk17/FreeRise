""" "סיכום שנתי": a year's income and spending, by month and category, beside the year before."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from freerise.cashflow.cycles import cycle_by_label, cycle_for, get_start_day, prev_cycle
from freerise.cashflow.summary import UNCATEGORIZED, CycleSummary, cycle_summaries
from freerise.models import Account, Transaction
from freerise.view import counted

SPENDING = ("fixed", "variable")  # savings deposits are shown apart
# Data that starts later than this into a month doesn't cover it.
PARTIAL = timedelta(days=3)
MAIN = Decimal("0.1")  # share of a year's money that makes an account one of its main ones


@dataclass
class Totals:
    income: Decimal = Decimal(0)
    spending: Decimal = Decimal(0)  # without savings deposits
    savings: Decimal = Decimal(0)
    net: Decimal = Decimal(0)  # income − spending − savings


@dataclass
class YearMonth:
    month: int
    totals: Totals
    before: Decimal | None  # last year's spending in that month, when they can be compared


@dataclass
class YearCategory:
    category_id: int | None
    name: str
    total: Decimal
    shared: Decimal  # of it, in the months compared with last year
    before: Decimal  # last year, in those months


@dataclass
class YearSummary:
    """Complete months only, so in January it's still last year's."""

    year: int
    years: list[int]  # the ones to choose from; empty: no complete month yet
    in_progress: bool
    months: list[YearMonth] = field(default_factory=list)
    totals: Totals = field(default_factory=Totals)
    shared_months: list[int] = field(default_factory=list)  # compared with last year's
    shared: Totals = field(default_factory=Totals)  # this year, in those months
    before: Totals = field(default_factory=Totals)  # last year, in those months
    categories: list[YearCategory] = field(default_factory=list)  # largest first
    # The account that keeps earlier months out of the comparison, and when its data starts.
    limited_by: tuple[int, date] | None = None


def totals(sums: list[CycleSummary]) -> Totals:
    t = Totals()
    for s in sums:
        by = {g.group: g.total for g in s.groups}
        t.income += s.income
        t.spending += sum(by[g] for g in SPENDING)
        t.savings += by["savings"]
        t.net += s.net
    return t


def category_totals(sums: list[CycleSummary]) -> dict[int | None, tuple[str, Decimal]]:
    """Spending per category, whether it counted as fixed or variable."""
    tot: dict[int | None, Decimal] = defaultdict(Decimal)
    names = {}
    for s in sums:
        for g in s.groups:
            if g.group in SPENDING:
                for c in g.categories:
                    tot[c.category_id] += c.total
                    names[c.category_id] = c.name or UNCATEGORIZED
    return {k: (names[k], v) for k, v in tot.items()}


def _data_start(
    session: Session, first_of: dict[int, tuple[int, date]], start: date, end: date
) -> tuple[date, int] | None:
    """From when the year's main accounts are all here, and the last of them to start.

    Banks give a year or so back, each its own, and before that an account's money is missing.
    An account that starts over a month after the rest of its login is a new one instead (a
    replaced card): nothing is missing."""
    login: dict[int, date] = {}
    for cred, first in first_of.values():
        login[cred] = min(first, login.get(cred, first))
    moved = dict(
        session.execute(
            select(Transaction.account_id, func.sum(func.abs(Transaction.amount)))
            .where(
                Transaction.account_id.in_(first_of),
                Transaction.effective_date.between(start, end),
            )
            .group_by(Transaction.account_id)
        ).all()
    )
    enough = sum(moved.values()) * MAIN
    return max(
        (
            (first, i)
            for i, (cred, first) in first_of.items()
            if moved.get(i, 0) >= enough and first <= login[cred] + timedelta(days=31)
        ),
        default=None,
    )


def year_summary(session: Session, today: date, year: int | None = None) -> YearSummary:
    """year: default the latest with a complete month. LookupError when it has no data."""
    start_day = get_start_day(session)
    latest = prev_cycle(cycle_for(today, start_day), start_day)  # complete
    first_of = {
        i: (cred, first)
        for i, cred, first in session.execute(
            select(
                Transaction.account_id, Account.credential_id, func.min(Transaction.effective_date)
            )
            .join(Account, Account.id == Transaction.account_id)
            .where(counted())
            .group_by(Transaction.account_id, Account.credential_id)
        )
    }
    first = min((d for _, d in first_of.values()), default=latest.end)
    begin = cycle_for(first, start_day)
    if first > begin.start + PARTIAL:  # connected in the middle of a month
        begin = cycle_for(begin.end + timedelta(days=1), start_day)
    if begin.start > latest.start:
        return YearSummary(today.year, [], False)
    years = list(range(begin.label_month.year, latest.label_month.year + 1))
    year = year or years[-1]
    if year not in years:
        raise LookupError(year)

    cycles = [cycle_by_label(y, m, start_day) for y in (year - 1, year) for m in range(1, 13)]
    now, last = {}, {}
    for s in cycle_summaries(
        session, [c for c in cycles if begin.start <= c.start <= latest.start]
    ):
        m = s.cycle.label_month
        if s.income or s.spending:
            (now if m.year == year else last)[m.month] = s

    shared, limited_by = sorted(now.keys() & last.keys()), None
    if shared:
        here = [now[m].cycle for m in sorted(now)]
        if starts := _data_start(session, first_of, here[0].start, here[-1].end):
            covered = [m for m in shared if starts[0] <= last[m].cycle.start + PARTIAL]
            if len(covered) < len(shared):
                shared, limited_by = covered, (starts[1], starts[0])
    a, b = [now[m] for m in shared], [last[m] for m in shared]

    total, same, before = (category_totals(x) for x in (list(now.values()), a, b))
    names = {k: v[0] for d in (before, total) for k, v in d.items()}
    zero = ("", Decimal(0))
    categories = [
        YearCategory(k, n, total.get(k, zero)[1], same.get(k, zero)[1], before.get(k, zero)[1])
        for k, n in names.items()
    ]
    categories.sort(key=lambda c: (-c.total, -c.before, c.name))
    return YearSummary(
        year,
        years,
        year == latest.label_month.year and latest.label_month.month < 12,
        [
            YearMonth(m, totals([now[m]]), totals([last[m]]).spending if m in shared else None)
            for m in sorted(now)
        ],
        totals(list(now.values())),
        shared,
        totals(a),
        totals(b),
        [c for c in categories if c.total or c.before],
        limited_by,
    )
