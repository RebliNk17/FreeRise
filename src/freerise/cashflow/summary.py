from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from freerise.cashflow.cycles import Cycle, get_start_day, prev_cycle
from freerise.cashflow.parts import txn_parts
from freerise.models import Account, Category, RecurringItem, Transaction
from freerise.view import counted

UNCATEGORIZED = "לא מסווג"
GROUPS = ("fixed", "variable", "savings", "income")
# Every expense and income counts, except a scraped card's bill from the bank (its purchases are
# counted instead) and what the user marked "להתעלם". Excluded accounts are left out by counted().
# ponytail: a transfer between two of our own scraped accounts counts on both sides (nets to 0).
NOT_COUNTED = ("card_bill", "ignore")
BASIS = (
    "הכנסה = סכומים חיוביים בקטגוריות הכנסה, בהעברות נכנסות ובתנועות לא מסווגות (כולל זיכויים); "
    "העברות יוצאות הן הוצאה; זיכויים בקטגוריות הוצאה מקטינים את ההוצאה; חיוב כרטיס אשראי "
    "והתעלמות אינם נספרים; חשבונות מוחרגים אינם נספרים; תנועות ממתינות נספרות; "
    "תשלומים של עסקאות בתשלומים וחיובים חוזרים מאושרים נספרים כהוצאה קבועה (ידועים מראש)."
)


def bucket(
    group: str | None, amount, installment_total: int | None, recurring: bool = False
) -> str | None:
    """The cash-flow group a transaction (part) counts in, or None if it isn't counted.

    group: its category's group (None = uncategorized, or a transfer: income if positive, else
    variable). Installment payments and confirmed recurring charges (recurring=True, see
    recurring_expense_keys) are known in advance, so they count as fixed (like RiseUp), whatever
    variable category they carry (a hotel paid in 6 under תיירות, a monthly car lease under רכב,
    rent sent by bank transfer)."""
    if group is None or group == "transfer":
        group = "income" if amount > 0 else "variable"
    if group == "variable" and ((installment_total or 0) > 1 or recurring):
        return "fixed"
    return group if group in GROUPS else None


def recurring_expense_keys(session: Session) -> set[str]:
    """Merchants of confirmed recurring expenses: their charges count as fixed (bucket)."""
    return set(
        session.scalars(
            select(RecurringItem.merchant_key).where(
                RecurringItem.direction == "expense", RecurringItem.status == "confirmed"
            )
        )
    )


@dataclass
class CategoryTotal:
    category_id: int | None
    name: str
    total: Decimal
    count: int


@dataclass
class GroupSummary:
    group: str
    total: Decimal
    categories: list[CategoryTotal] = field(default_factory=list)


@dataclass
class CycleSummary:
    cycle: Cycle
    income: Decimal
    spending: Decimal
    net: Decimal
    verdict: Literal["positive", "negative"]
    groups: list[GroupSummary]
    uncategorized_total: Decimal  # sum of absolute amounts of uncategorized txns
    uncategorized_count: int
    pending_count: int
    income_fixed: Decimal = Decimal(0)  # income from non-dismissed recurring income items
    income_variable: Decimal = Decimal(0)  # income - income_fixed
    basis: str = BASIS


def cycle_summary(session: Session, cycle: Cycle) -> CycleSummary:
    return cycle_summaries(session, [cycle])[0]


def cycle_summaries(session: Session, cycles: list[Cycle]) -> list[CycleSummary]:
    """One CycleSummary per cycle, in the given order. The database adds up all of them at once:
    a screen that compares months shouldn't load every transaction of every month."""
    if not cycles:
        return []
    fixed_keys = set(
        session.scalars(
            select(RecurringItem.merchant_key).where(
                RecurringItem.direction == "income",
                RecurringItem.status != "dismissed",
                RecurringItem.merchant_key != "",
            )
        )
    )
    in_range = (
        Transaction.effective_date >= min(c.start for c in cycles),
        Transaction.effective_date <= max(c.end for c in cycles),
    )
    which = case(
        *((Transaction.effective_date.between(c.start, c.end), i) for i, c in enumerate(cycles))
    )
    p = txn_parts()  # a split txn counts as its parts
    # Everything bucket() looks at, so each group of rows falls in one bucket.
    keys = select(
        which.label("cycle"),
        p.c.category_id,
        (p.c.amount > 0).label("positive"),
        func.coalesce(Transaction.installment_total > 1, False).label("installment"),
        Transaction.merchant_key.in_(recurring_expense_keys(session)).label("recurring"),
        Transaction.merchant_key.in_(fixed_keys).label("fixed_income"),
        p.c.amount,
    )
    q = (
        keys.join(p, p.c.txn_id == Transaction.id)
        .join(Account, Account.id == Transaction.account_id)
        .where(counted(), *in_range)
        .subquery()
    )
    by = (
        q.c.cycle,
        q.c.category_id,
        q.c.positive,
        q.c.installment,
        q.c.recurring,
        q.c.fixed_income,
    )
    rows = session.execute(
        select(*by, func.sum(q.c.amount), func.count())
        .where(q.c.cycle.is_not(None))
        .group_by(*by)
        .order_by(*by)
    ).all()
    pending = dict(
        session.execute(
            select(which, func.count())
            .select_from(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .where(counted(), Transaction.status == "pending", *in_range)
            .group_by(text("1"))
        ).all()
    )
    cats = {c.id: c for c in session.scalars(select(Category))}
    per_cycle: dict[int, list] = defaultdict(list)
    for i, *rest in rows:
        per_cycle[i].append(rest)
    return [_summary(c, per_cycle[i], cats, pending.get(i, 0)) for i, c in enumerate(cycles)]


def _summary(cycle: Cycle, rows: list, cats: dict[int, Category], pending: int) -> CycleSummary:
    # (group, category_id, name) -> [signed sum, count]
    acc: dict[tuple[str, int | None, str], list] = {}
    unc_total, unc_count, income_fixed = Decimal(0), 0, Decimal(0)
    for cid, positive, installment, recurring, fixed_income, amount, n in rows:
        cat = cats.get(cid)
        g = bucket(
            cat.group if cat else None, 1 if positive else -1, 2 if installment else None, recurring
        )
        if g is None:  # card_bill / ignore
            continue
        if cat is None:
            unc_total += abs(amount)
            unc_count += n
        if g == "income" and fixed_income:
            income_fixed += amount
        e = acc.setdefault((g, cid, cat.name if cat else UNCATEGORIZED), [Decimal(0), 0])
        e[0] += amount
        e[1] += n

    groups = []
    for g in GROUPS:
        sign = 1 if g == "income" else -1  # spending reported positive
        totals = [
            CategoryTotal(cid, name, sign * v[0], v[1])
            for (grp, cid, name), v in acc.items()
            if grp == g
        ]
        totals.sort(key=lambda c: c.total, reverse=True)
        groups.append(GroupSummary(g, sum((c.total for c in totals), Decimal(0)), totals))
    by = {g.group: g.total for g in groups}
    spending = by["fixed"] + by["variable"] + by["savings"]
    net = by["income"] - spending
    return CycleSummary(
        cycle,
        by["income"],
        spending,
        net,
        "positive" if net >= 0 else "negative",
        groups,
        unc_total,
        unc_count,
        pending,
        income_fixed,
        by["income"] - income_fixed,
    )


def cycle_history(session: Session, end_cycle: Cycle, n: int = 6) -> list[tuple[Cycle, Decimal]]:
    start_day = get_start_day(session)
    cycles = [end_cycle]
    for _ in range(n - 1):
        cycles.append(prev_cycle(cycles[-1], start_day))
    cycles.reverse()
    return [(s.cycle, s.net) for s in cycle_summaries(session, cycles)]
