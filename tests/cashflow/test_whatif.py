from datetime import date
from decimal import Decimal
from itertools import pairwise

from freerise.cashflow.cycles import cycle_by_label
from freerise.cashflow.plan import (
    CyclePlan,
    WeekPlan,
    projected_month_end,
    projected_spending,
    usual_variable,
)
from freerise.cashflow.summary import CycleSummary, GroupSummary
from freerise.cashflow.whatif import what_if

OCT = cycle_by_label(2026, 10, 10)  # 10.10 - 9.11, 31 days


def _plan(*purchases):
    spent = sum(purchases, Decimal(0))
    allowance = Decimal(4000)
    weeks = [
        WeekPlan(date(2026, 10, 10), date(2026, 10, 10), Decimal(0), Decimal(0), Decimal(0)),
        WeekPlan(date(2026, 10, 11), date(2026, 10, 17), Decimal(0), Decimal(0), Decimal(0)),
        WeekPlan(date(2026, 10, 18), date(2026, 10, 24), spent, Decimal(1000), 1000 - spent),
        WeekPlan(date(2026, 10, 25), date(2026, 10, 31), Decimal(0), Decimal(1000), Decimal(1000)),
        WeekPlan(date(2026, 11, 1), date(2026, 11, 7), Decimal(0), Decimal(1000), Decimal(1000)),
        WeekPlan(date(2026, 11, 8), date(2026, 11, 9), Decimal(0), Decimal(1000), Decimal(1000)),
    ]
    return CyclePlan(
        OCT, Decimal(20000), Decimal(14000), Decimal(2000), allowance, spent,
        allowance - spent, Decimal(0), weeks, [], [], [], [(1, x) for x in purchases],
    )  # fmt: skip


def test_whatif_math():
    # 1,100 spent in 11 of 31 days -> 100/day -> 3,100 variable -> 6000 − 3100
    r = what_if(_plan(Decimal(1100)), date(2026, 10, 20), [Decimal(-400), Decimal(100)], [])
    assert (r.monthly_delta, r.yearly_impact) == (-300, -3600)
    assert r.baseline.variable_allowance == 4000 and r.scenario.variable_allowance == 3700
    # -300 split by days: the current week holds 7 of the 23 remaining days
    assert (r.baseline.weekly_left, r.scenario.weekly_left) == (-100, Decimal("-191.30"))
    # the delta is applied once, on top of the same spending pace
    assert (r.baseline.month_end, r.scenario.month_end) == (2900, 2600)


def test_whatif_no_change():
    r = what_if(_plan(Decimal(3100)), date(2026, 10, 20), [], [])
    assert r.baseline == r.scenario and r.yearly_impact == 0
    assert r.baseline.month_end == Decimal("-2736.36")


def _hist(*variable):
    return [
        CycleSummary(OCT, v, v, Decimal(0), "positive", [GroupSummary("variable", v)], 0, 0, 0)
        for v in map(Decimal, variable)
    ]


def test_projected_month_end_mixes_this_cycle_with_past_ones():
    hist = _hist(3100, 6200, 1000, 3100, 3100, 3000)  # median 3100 / 31 = 100 a day
    p = _plan(*[Decimal(200)] * 10)  # by day 10: 200 a day
    # 10 days of 31 at 200, 21 at 100: the pace for the 21 days left
    pace = (Decimal(200) * 10 + Decimal(100) * 21) / 31
    end = projected_month_end(p, date(2026, 10, 19), hist)
    assert end == 6000 - 2000 - pace * 21
    # no history: this cycle's pace alone
    assert projected_month_end(p, date(2026, 10, 19), []) == 6000 - 2000 - Decimal(200) * 21
    # cycles without variable spending say nothing about the pace either
    assert projected_month_end(p, date(2026, 10, 19), _hist(0, 0)) == 6000 - 2000 - 200 * 21
    # the last day: nothing left to guess
    assert projected_month_end(p, date(2026, 11, 9), hist) == 4000


def test_one_big_purchase_is_not_projected_again():
    hist = _hist(3100)
    small = [Decimal(100)] * 8
    fridge = _plan(Decimal(3000), *small)
    without = _plan(*small)
    for day in range(10, 32):  # from the first day on
        a, b = (projected_month_end(p, date(2026, 10, day), hist) for p in (fridge, without))
        # it costs what it cost, and at most a tenth of the month more
        assert 3000 <= b - a <= 3000 + 380
    # and the forecast moves smoothly: a quiet day is worth about two usual days, never thousands
    ends = [projected_month_end(fridge, date(2026, 10, d), hist) for d in range(12, 20)]
    assert all(0 < y - x < 250 for x, y in pairwise(ends))


def test_usual_month_of_a_short_history():
    assert usual_variable(_hist(3000, 5000, 100)) == 4000  # its first month may be a partial one
    assert usual_variable(_hist(900)) == 900  # better than nothing
    assert usual_variable(_hist(3000, 5000, 4000, 4000, 4000, 100)) == 4000
    assert usual_variable([]) == 0


def test_much_more_than_usual_is_still_projected():
    """₪50 a month until the cards were connected: a purchase isn't cut down to ₪5."""
    end = projected_spending([Decimal(200)] * 15, Decimal(50), 15, 31, Decimal("0.1"))
    assert 3000 + 1500 < end < 6200


def test_projected_spending_refunds():
    usual, share = Decimal(3100), Decimal("0.1")
    # a large refund lowers the pace by no more than a large purchase raises it
    assert projected_spending([Decimal(-3000)], usual, 10, 31, share) > -3000 + 21 * 50
    # and spending never runs backwards
    assert projected_spending([Decimal(-500)], Decimal(0), 10, 31, share) == -500
