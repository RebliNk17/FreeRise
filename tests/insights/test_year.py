from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from freerise.insights.year import year_summary
from freerise.models import Account, Category, Credential, Transaction

TODAY = date(2026, 10, 23)  # October (10.10-9.11) isn't over: Jan-Sep are complete
_n = 0


def _acct(session, kind="bank", excluded=False):
    a = Account(
        credential=Credential(provider="x", label="l", owner="o", secret_enc=b""),
        provider_account_id=kind,
        kind=kind,
        display_name=kind,
        excluded=excluded,
    )
    session.add(a)
    session.flush()
    return a


def _tx(session, a, d, amount, cat, **kw):
    global _n
    _n += 1
    session.add(
        Transaction(
            account_id=a.id,
            txn_key=f"y{_n}",
            date=d,
            processed_date=d,
            amount=Decimal(amount),
            description=cat,
            merchant_key=cat,
            status="completed",
            category_id=session.scalar(select(Category.id).where(Category.name == cat)),
            raw={},
            **kw,
        )
    )
    session.flush()


def _month(session, a, y, m, food=1000, rent=3000, income=10000, savings=500):
    _tx(session, a, date(y, m, 11), income, "משכורת")
    _tx(session, a, date(y, m, 12), -rent, "דיור")
    _tx(session, a, date(y, m, 13), -food, "כלכלה")
    _tx(session, a, date(y, m, 14), -savings, "השקעה וחיסכון")


def test_year_against_the_same_months_last_year(session):
    a = _acct(session)
    for m in range(4, 13):  # last year's data starts in April
        _month(session, a, 2025, m, food=800)
    for m in range(1, 11):
        _month(session, a, 2026, m, rent=3300)
    _tx(session, a, date(2026, 5, 20), -600, "כלכלה", installment_total=3, installment_number=1)
    _tx(session, a, date(2025, 6, 20), -4000, "תיירות")
    _tx(session, a, date(2025, 11, 20), -999, "קניות")  # a month this year hasn't had yet

    y = year_summary(session, TODAY)
    assert (y.year, y.years, y.in_progress) == (2026, [2025, 2026], True)
    assert [m.month for m in y.months] == list(range(1, 10))
    t = y.totals
    assert (t.income, t.spending, t.savings) == (90000, 9 * 4300 + 600, 4500)
    assert t.net == t.income - t.spending - t.savings

    # compared over April-September only
    assert y.shared_months == [4, 5, 6, 7, 8, 9]
    assert (y.shared.spending, y.before.spending) == (6 * 4300 + 600, 6 * 3800 + 4000)
    assert [m.before for m in y.months][2:7] == [None, 3800, 3800, 7800, 3800]
    cats = {c.name: (c.total, c.shared, c.before) for c in y.categories}
    assert cats == {
        "דיור": (9 * 3300, 6 * 3300, 6 * 3000),
        "כלכלה": (9600, 6600, 4800),  # the installment too, though it's a fixed expense
        "תיירות": (0, 0, 4000),  # nothing this year is news as well
    }
    assert [c.name for c in y.categories] == ["דיור", "כלכלה", "תיירות"]
    assert y.limited_by is None

    old = year_summary(session, TODAY, 2025)
    assert not old.in_progress and old.shared_months == [] and old.before.spending == 0
    assert len(old.months) == 9
    with pytest.raises(LookupError):
        year_summary(session, TODAY, 2024)


def test_starts_with_the_first_whole_month(session):
    a = _acct(session)
    _tx(session, a, date(2024, 12, 28), -100, "כלכלה")  # December's month, but only its end
    for m in range(1, 13):
        _month(session, a, 2025, m)
    for m in range(1, 11):
        _month(session, a, 2026, m)
    assert year_summary(session, TODAY).years == [2025, 2026]
    assert len(year_summary(session, TODAY, 2025).months) == 12


def test_january_shows_the_year_that_ended(session):
    a = _acct(session)
    for m in range(1, 13):
        _month(session, a, 2026, m)
    y = year_summary(session, date(2027, 1, 5))  # December (10.12-9.1) isn't over
    assert (y.year, len(y.months), y.in_progress) == (2026, 11, True)
    y = year_summary(session, date(2027, 1, 20))
    assert (y.year, len(y.months), y.in_progress) == (2026, 12, False)


def _two_years(session, a, start=1, **kw):
    for m in range(start, 13):
        _month(session, a, 2025, m, **kw)
    for m in range(1, 11):
        _month(session, a, 2026, m, **kw)


def test_months_missing_a_main_account_are_not_compared(session):
    """The bank gave a year back and the card two: before June, last year has no salary."""
    card, bank = _acct(session, "card"), _acct(session)
    _two_years(session, card, food=2000, rent=1, income=1, savings=1)
    _two_years(session, bank, start=6)
    y = year_summary(session, TODAY)
    assert y.shared_months == [6, 7, 8, 9] and y.before.income == 4 * 10001
    assert y.limited_by == (bank.id, date(2025, 6, 11))
    assert [m.before is None for m in y.months] == [True] * 5 + [False] * 4
    assert len(y.months) == 9 and y.years == [2025, 2026]  # shown all the same


def test_a_new_card_or_a_minor_account_does_not_limit_the_comparison(session):
    bank, minor = _acct(session), _acct(session)
    _two_years(session, bank)
    for m in range(1, 11):  # its data starts this year, but it's 1% of the money
        _tx(session, minor, date(2026, m, 20), -100, "קניות")
    new = Account(
        credential=bank.credential, provider_account_id="n", kind="card", display_name="n"
    )
    session.add(new)
    session.flush()
    for m in range(1, 11):  # a new card of the same login
        _tx(session, new, date(2026, m, 20), -4000, "קניות")
    y = year_summary(session, TODAY)
    assert y.shared_months == list(range(1, 10)) and y.limited_by is None


def test_no_data(session):
    y = year_summary(session, TODAY)
    assert (y.years, y.months, y.categories) == ([], [], [])
    a = _acct(session, excluded=True)
    _month(session, a, 2026, 3)
    assert year_summary(session, TODAY).years == []
    b = _acct(session, "card")
    _tx(session, b, date(2026, 10, 12), -50, "כלכלה")  # only the month in progress
    assert year_summary(session, TODAY).years == []
