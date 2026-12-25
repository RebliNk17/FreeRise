from dataclasses import replace
from datetime import date
from decimal import Decimal

import httpx
import pytest
from fakes import account, fake_factory, ok, txn
from scraper.models.transaction import TransactionStatus
from sqlalchemy import select

from freerise.models import Transaction
from freerise.sync import fx
from freerise.sync.service import run_credential


@pytest.fixture
def rates(monkeypatch):
    """Frankfurter answering 3.5 for every day; `rates.up = False` takes it down."""

    class Rates:
        up, urls = True, []

    r = Rates()

    def get(url, params, **_):
        r.urls.append((url, params["base"]))
        if not r.up:
            raise httpx.ConnectError("down")
        request = httpx.Request("GET", url)
        return httpx.Response(200, json={"rates": {"ILS": 3.5}}, request=request)

    r.urls = []
    monkeypatch.setattr(fx.httpx, "get", get)
    fx.ils_rate.cache_clear()
    yield r
    fx.ils_rate.cache_clear()


def usd(amount=-12.0, **kw):
    """A dollar-billed charge."""
    return replace(
        txn(amount, "APPLE", identifier="u1", **kw), original_currency="USD", charged_currency="USD"
    )


async def sync(sf, credential, *txns):
    result = ok(account("1111", *txns))
    return await run_credential(sf, credential.id, "manual", scraper_factory=fake_factory(result))


def rows(sf):
    with sf() as s:
        return {t.description: t for t in s.scalars(select(Transaction))}


async def test_dollar_billed_charge_is_stored_in_shekels(sf, credential, rates):
    ils = txn(-50, "חנות", identifier="i1")
    yen = replace(
        txn(-195, "TOKYO", identifier="y1"), original_amount=-10000, original_currency="JPY"
    )
    yen = replace(yen, charged_currency="ILS")
    assert (await sync(sf, credential, usd(), ils, yen)).status == "success"
    got = rows(sf)
    assert got["APPLE"].amount == Decimal("-42.00")
    assert (got["APPLE"].original_amount, got["APPLE"].original_currency) == (-12, "USD")
    assert (
        got["APPLE"].raw["charged_amount"] == -12 and got["APPLE"].raw["charged_currency"] == "USD"
    )
    assert got["חנות"].amount == -50 and got["TOKYO"].amount == -195
    assert rates.urls == [(f"{fx.URL}/2026-10-01", "USD")]  # the purchase day, asked once
    again = await sync(sf, credential, usd(), ils, yen)
    assert (again.added, again.updated) == (0, 0)


async def test_refund_and_pending_convert_too(sf, credential, rates):
    await sync(sf, credential, usd(8.0, status=TransactionStatus.PENDING))
    assert rows(sf)["APPLE"].amount == Decimal("28.00")


async def test_no_rate_fails_the_sync_instead_of_storing_dollars(sf, credential, rates):
    rates.up = False
    run = await sync(sf, credential, usd())
    assert run.status == "failed" and "no USD exchange rate" in run.error
    assert rows(sf) == {}
    rates.up = True  # a failure isn't remembered
    assert (await sync(sf, credential, usd())).status == "success"


async def test_charges_stored_before_are_converted_once(sf, credential, rates):
    old = replace(txn(-12, "OLD", identifier="o1"), original_currency="USD", charged_currency="ILS")
    symbol = replace(txn(-5, "SYMBOL", identifier="o2"), original_currency='ש"ח')
    await sync(sf, credential, txn(-1, "x", identifier="x"))
    # As versions before this one left them: outside the window later syncs fetch.
    with sf.begin() as s:
        acc = s.scalar(select(Transaction.account_id))
        for t in (old, symbol):
            s.add(
                Transaction(
                    account_id=acc,
                    txn_key=t.identifier,
                    date=date(2026, 5, 1),
                    processed_date=date(2026, 6, 10),
                    amount=Decimal(str(t.charged_amount)),
                    original_amount=Decimal(str(t.original_amount)),
                    original_currency=t.original_currency,
                    description=t.description,
                    merchant_key=t.description,
                    identifier=t.identifier,
                    status="completed",
                    raw={
                        "charged_amount": t.charged_amount,
                        "charged_currency": t.charged_currency,
                    },
                )
            )
    rates.up = False  # history waits; the sync itself goes on
    assert (await sync(sf, credential, txn(-1, "x", identifier="x"))).status == "success"
    assert rows(sf)["OLD"].amount == -12
    rates.up = True
    for _ in range(2):
        await sync(sf, credential, txn(-1, "x", identifier="x"))
        assert rows(sf)["OLD"].amount == Decimal("-42.00")
        assert rows(sf)["SYMBOL"].amount == -5


def test_future_installments_use_todays_rate(rates):
    fx.to_ils(Decimal(-10), "$", date(2100, 1, 1))
    assert rates.urls == [(f"{fx.URL}/{date.today()}", "USD")]
