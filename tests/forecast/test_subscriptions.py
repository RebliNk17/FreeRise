from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from freerise.forecast.next_cycle import add_months
from freerise.forecast.recurring import detect_recurring, set_status
from freerise.forecast.subscriptions import subscriptions
from freerise.models import Account, Category, Credential, Transaction

TODAY = date(2026, 10, 23)
_n = 0


def _acct(session, kind="card", excluded=False):
    cred = Credential(provider="x", label="l", owner="o", secret_enc=b"s")
    a = Account(
        credential=cred, provider_account_id=kind, kind=kind, display_name=kind, excluded=excluded
    )
    session.add(a)
    session.flush()
    return a


def _charges(session, a, key, amounts, cat=None, last=date(2026, 10, 15), step=1, usd=None):
    """One charge every `step` months, the last on `last`. usd: the merchant's own prices."""
    global _n
    cid = session.scalar(select(Category.id).where(Category.name == cat)) if cat else None
    for i, amount in enumerate(amounts):
        _n += 1
        d = add_months(last, step * (i - len(amounts) + 1))
        session.add(
            Transaction(
                account_id=a.id,
                txn_key=f"s{_n}",
                date=d,
                processed_date=d,
                amount=-Decimal(str(amount)),
                original_amount=-Decimal(str(usd[i] if usd else amount)),
                original_currency="$" if usd else "ILS",
                description=key,
                merchant_key=key,
                category_id=cid,
                status="completed",
                raw={},
            )
        )
    session.flush()


def _subs(session, today=TODAY):
    detect_recurring(session, today)
    return {x.merchant_key: x for x in subscriptions(session, today)}


def test_what_is_a_subscription(session):
    card, bank = _acct(session), _acct(session, "bank")
    _charges(session, card, "netflix", [55] * 5, "דיגיטל")
    _charges(session, card, "gym", [220] * 5, "ספורט")
    _charges(session, card, "new app", [19] * 5)  # no category yet, on a card
    _charges(session, bank, "transfer", [900] * 5)  # confirmed on its own, but from the bank
    _charges(session, bank, "harel", [450] * 5, "ביטוח")
    _charges(session, bank, "deposit", [1000] * 5, "השקעה וחיסכון")
    _charges(session, card, "theatre", [80, 210, 140, 300, 95], "פנאי")  # just goes a lot
    _charges(session, card, "gone", [30] * 5, "דיגיטל")
    set_status(session, next(i.id for i in detect_recurring(session, TODAY) if i.label == "gone"),
               "dismissed")  # fmt: skip
    got = _subs(session)
    assert {k: x.kind for k, x in got.items()} == {
        "netflix": "subscription",
        "gym": "subscription",
        "new app": "subscription",
        "transfer": "bill",
        "harel": "bill",
    }
    assert list(got) == ["transfer", "harel", "gym", "netflix", "new app"]  # dearest first
    assert got["netflix"].yearly == 660 and not got["netflix"].estimated
    assert got["netflix"].next_date == date(2026, 11, 15)


def test_excluded_account_is_left_out(session):
    _charges(session, _acct(session), "netflix", [55] * 5, "דיגיטל")
    assert "netflix" in _subs(session)
    session.scalar(select(Account)).excluded = True
    session.flush()
    assert not subscriptions(session, TODAY)


def test_yearly_cost_by_cadence(session):
    card = _acct(session)
    _charges(session, card, "water", [100, 140, 120, 160, 130, 150], "מים", step=2)
    _charges(session, card, "prime", [300, 360], "קניות", step=12)
    _charges(session, card, "phone", [40, 95, 60, 150, 75, 120], "תקשורת")
    got = _subs(session)
    # changes from bill to bill: the past year's average, six times a year
    assert got["water"].estimated and got["water"].yearly == 800
    assert got["phone"].estimated and got["phone"].yearly == 540 * 2
    # once a year: what it cost this time, not a median with last year's
    assert (got["prime"].amount, got["prime"].yearly) == (360, 360)


def test_two_purchases_a_year_apart(session):
    """One shop, two Octobers: a subscription only if it costs the same or says so."""
    card = _acct(session)
    _charges(session, card, "shoes", [250, 280], "קניות", step=12)
    _charges(session, card, "domain", [59, 60], "קניות", step=12)
    _charges(session, card, "amazon prime", [299, 349], "קניות", step=12)
    _charges(session, card, "car insurance", [3100, 3900], "ביטוח", step=12)
    _charges(session, card, "vet", [300, 300], "חיות מחמד", step=12)
    got = _subs(session)
    assert {k: x.kind for k, x in got.items()} == {
        "domain": "subscription",
        "amazon prime": "subscription",
        "car insurance": "bill",
    }
    assert got["car insurance"].rise_yearly == 800
    assert got["domain"].rise is None  # a shekel


def test_price_rise(session):
    card = _acct(session)
    _charges(session, card, "netflix", ["54.9", "54.9", "54.9", "69.9", "69.9"], "דיגיטל")
    _charges(session, card, "prime", [300, 360], "קניות", step=12)
    _charges(session, card, "electricity", [410, 380, 520, 610, 640], "חשמל")
    _charges(session, card, "cheaper", [60, 60, 60, 40, 40], "דיגיטל")
    got = _subs(session)
    up = got["netflix"].rise
    assert (up.old, up.new, up.currency) == (Decimal("54.9"), Decimal("69.9"), "ILS")
    assert up.since == date(2026, 9, 15)
    assert got["netflix"].rise_yearly == 180
    assert got["netflix"].amount == Decimal("69.9")  # the new price, at once
    assert got["prime"].rise_yearly == 60  # compared to the one charge before it
    assert got["electricity"].rise is None and got["cheaper"].rise is None


def test_price_rise_is_measured_in_the_merchants_currency(session):
    card = _acct(session)
    # the same $20, a weaker shekel every month
    _charges(session, card, "same", [70, 72, 75, 78], "דיגיטל", usd=[20, 20, 20, 20])
    _charges(session, card, "dearer", [70, 72, 75, "97.5"], "דיגיטל", usd=[20, 20, 20, 25])
    got = _subs(session)
    assert got["same"].rise is None
    up = got["dearer"].rise
    assert (up.old, up.new, up.currency) == (20, 25, "USD")
    assert up.extra == Decimal("19.50")  # $5 at the latest charge's rate
    assert got["dearer"].rise_yearly == 234


def test_price_rise_older_than_a_year_is_history(session):
    card = _acct(session)
    _charges(session, card, "old", [50] * 3 + [70] * 14, "דיגיטל")
    x = _subs(session)["old"]
    assert x.rise is None and x.amount == 70


def test_two_plans_on_one_day(session):
    card = _acct(session)
    _charges(session, card, "phone", [30, 30, 30, 90], "תקשורת")
    _charges(session, card, "phone", [30] * 4, "תקשורת")
    x = _subs(session)["phone"]
    assert x.rise is None  # can't tell which of them went up
    assert x.yearly == 60 * 12  # both of them; 120 a month once it repeats


def test_a_double_charge_long_ago_does_not_hide_a_rise(session):
    card = _acct(session)
    _charges(session, card, "netflix", [50] * 6 + [60], "דיגיטל")
    _charges(session, card, "netflix", [50], "דיגיטל", last=date(2026, 5, 15))
    assert _subs(session)["netflix"].rise_yearly == 120


@pytest.mark.parametrize(
    ("days", "expected"),
    [(33, "live"), (44, "live"), (46, "stopped"), (155, "stopped"), (156, None)],
)
def test_stopped(session, days, expected):
    """A month between charges is at most 35 days, ten more to show up here."""
    last = TODAY - timedelta(days=days)
    _charges(session, _acct(session), "netflix", [55] * 5, "דיגיטל", last=last)
    detect_recurring(session, last)
    x = {x.merchant_key: x for x in subscriptions(session, TODAY)}.get("netflix")
    assert (x and ("stopped" if x.stopped else "live")) == expected
