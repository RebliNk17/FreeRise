from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from freerise.accounts import account_labels
from freerise.api.deps import DB, today
from freerise.api.routes_cashflow import CycleOut
from freerise.cashflow.cycles import cycle_by_label, cycle_for, get_start_day
from freerise.cashflow.summary import cycle_summaries
from freerise.insights.engine import compute_insights, dismiss, run, snooze
from freerise.insights.history import cycles_before, value_of
from freerise.insights.progress import progress
from freerise.insights.year import year_summary

router = APIRouter()


class InsightAction(BaseModel):
    label: str
    method: Literal["POST", "PUT", "DELETE"]
    path: str  # under /api


class InsightOut(BaseModel):
    key: str
    kind: str
    severity: Literal["info", "warning", "positive"]
    title: str
    body: str
    action_label: str | None
    link: str | None
    amount: float | None
    actions: list[InsightAction] | None = None


class CycleNet(BaseModel):
    cycle: CycleOut
    net: float


class CategoryChange(BaseModel):
    category_id: int | None
    name: str
    previous: float  # monthly average, previous 3 cycles
    current: float  # monthly average, latest 3 cycles
    change_pct: float  # (current − previous) ÷ previous


class ProgressOut(BaseModel):
    cycles: list[CycleNet]  # oldest first
    avg_net: float
    positive_cycles: int
    savings_total: float
    savings_avg: float
    increases: list[CategoryChange]
    decreases: list[CategoryChange]
    cumulative_net: float
    since: date | None


@router.get("/insights")
def list_insights(db: DB) -> list[InsightOut]:
    return [InsightOut(**vars(i)) for i in compute_insights(db, today())]


def _current(db: DB, key: str) -> str:
    """Only keys the engine produces right now may be hidden (no junk rows)."""
    if key not in {i.key for i in run(db, today())}:
        raise HTTPException(404, "no such insight")
    return key


@router.post("/insights/{key}/snooze", status_code=204)
def snooze_insight(key: str, db: DB) -> None:
    snooze(db, _current(db, key))
    db.commit()


@router.post("/insights/{key}/dismiss", status_code=204)
def dismiss_insight(key: str, db: DB) -> None:
    dismiss(db, _current(db, key))
    db.commit()


@router.get("/progress")
def get_progress(db: DB) -> ProgressOut:
    p = progress(db, today())
    return ProgressOut(
        cycles=[CycleNet(cycle=CycleOut.of(c), net=n) for c, n in p.cycles],
        avg_net=p.avg_net,
        positive_cycles=p.positive_cycles,
        savings_total=p.savings_total,
        savings_avg=p.savings_avg,
        increases=[CategoryChange(**vars(x)) for x in p.increases],
        decreases=[CategoryChange(**vars(x)) for x in p.decreases],
        cumulative_net=p.cumulative_net,
        since=p.since,
    )


class MonthTotal(BaseModel):
    label_year: int
    label_month: int
    total: float


class CategoryRef(BaseModel):
    category_id: int
    name: str


class ProgressHistoryOut(BaseModel):
    """Last `months` complete cycles, oldest first; totals positive."""

    cycles: list[MonthTotal]
    average: float  # over the cycles that have any data
    categories: list[CategoryRef]  # this group's categories seen in the period (filter options)


@router.get("/progress/history")
def progress_history(
    db: DB,
    group: Literal["income", "fixed", "variable"],
    months: Annotated[int, Query(ge=1, le=24)] = 6,
    category_id: int | None = None,
) -> ProgressHistoryOut:
    cycles = cycles_before(db, cycle_for(today(), get_start_day(db)), months)
    sums = cycle_summaries(db, cycles)
    names = {
        c.category_id: c.name
        for s in sums
        for g in s.groups
        if g.group == group
        for c in g.categories
        if c.category_id is not None
    }
    values = [value_of(s, group, category_id) for s in sums]
    with_data = [v for v, s in zip(values, sums, strict=True) if s.income or s.spending]
    return ProgressHistoryOut(
        cycles=[
            MonthTotal(label_year=c.label_month.year, label_month=c.label_month.month, total=v)
            for c, v in zip(cycles, values, strict=True)
        ],
        average=sum(with_data) / len(with_data) if with_data else 0,
        categories=[
            CategoryRef(category_id=k, name=v) for k, v in sorted(names.items(), key=lambda x: x[1])
        ],
    )


class YearTotals(BaseModel):
    income: float
    spending: float  # without savings deposits
    savings: float
    net: float


class YearMonthOut(YearTotals):
    month: int
    before: float | None  # last year's spending in that month, when they can be compared


class YearCategoryOut(BaseModel):
    category_id: int | None
    name: str
    total: float
    shared: float  # of it, in shared_months
    before: float  # last year, in shared_months


class DataStart(BaseModel):
    """An account whose data starts after the months that could be compared do."""

    label: str
    since: date


class YearOut(BaseModel):
    """Complete months only. Last year is compared over shared_months: the ones both years have
    from all the main accounts."""

    year: int
    years: list[int]  # to choose from; empty: no complete month yet
    in_progress: bool
    months: list[YearMonthOut]
    totals: YearTotals
    shared_months: list[int]
    shared: YearTotals  # this year, in shared_months
    before: YearTotals  # last year, in shared_months
    categories: list[YearCategoryOut]  # largest first
    limited_by: DataStart | None  # why earlier months aren't compared
    start: date  # of the months counted here, to list their transactions
    end: date


@router.get("/progress/year")
def get_year(db: DB, year: int | None = None) -> YearOut:
    try:
        y = year_summary(db, today(), year)
    except LookupError:
        raise HTTPException(404, "no data for this year") from None
    labels, start_day = account_labels(db), get_start_day(db)
    months = [m.month for m in y.months] or [1, 12]
    return YearOut(
        year=y.year,
        years=y.years,
        in_progress=y.in_progress,
        months=[YearMonthOut(month=m.month, before=m.before, **vars(m.totals)) for m in y.months],
        totals=YearTotals(**vars(y.totals)),
        shared_months=y.shared_months,
        shared=YearTotals(**vars(y.shared)),
        before=YearTotals(**vars(y.before)),
        categories=[YearCategoryOut(**vars(c)) for c in y.categories],
        limited_by=y.limited_by and DataStart(label=labels[y.limited_by[0]], since=y.limited_by[1]),
        start=cycle_by_label(y.year, months[0], start_day).start,
        end=cycle_by_label(y.year, months[-1], start_day).end,
    )
