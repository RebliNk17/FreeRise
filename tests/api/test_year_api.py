from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from freerise.api.deps import today
from freerise.cashflow.cycles import cycle_by_label, cycle_for, prev_cycle
from freerise.crypto import encrypt_json
from freerise.models import Account, Category, Credential, Transaction


def _seed(sf):
    """₪100 a month on groceries last year and ₪150 since, for the past 24 complete months."""
    with sf() as s:
        c = Credential(provider="max", label="Max", owner="o", secret_enc=encrypt_json({}))
        s.add(c)
        s.flush()
        a = Account(
            credential_id=c.id, provider_account_id="1234", kind="card", display_name="Max 1234"
        )
        s.add(a)
        s.flush()
        cid = s.scalar(select(Category.id).where(Category.name == "כלכלה"))
        cycle, year = cycle_for(today(), 10), None
        for i in range(24):
            cycle = prev_cycle(cycle, 10)
            year = year or cycle.label_month.year
            s.add(
                Transaction(
                    account_id=a.id,
                    txn_key=f"y{i}",
                    date=cycle.start + timedelta(days=1),
                    processed_date=cycle.start,
                    amount=Decimal(-150 if cycle.label_month.year == year else -100),
                    description="שופרסל",
                    merchant_key="shufersal",
                    category_id=cid,
                    status="completed",
                    raw={},
                )
            )
        s.commit()
        return year


def test_year(authed, sf):
    year = _seed(sf)
    r = authed.get("/api/progress/year").json()
    n = len(r["months"])
    assert r["year"] == year and year - 1 in r["years"]
    assert r["shared_months"] == list(range(1, n + 1)) and r["in_progress"] == (n < 12)
    assert r["totals"] == {
        "income": 0,
        "spending": 150 * n,
        "savings": 0,
        "net": -150 * n,
    }
    assert r["shared"] == r["totals"] and r["before"]["spending"] == 100 * n
    assert r["months"][0] == {
        "month": 1,
        "income": 0,
        "spending": 150,
        "savings": 0,
        "net": -150,
        "before": 100,
    }
    [cat] = r["categories"]
    assert (cat["name"], cat["total"], cat["shared"], cat["before"]) == (
        "כלכלה",
        150 * n,
        150 * n,
        100 * n,
    )
    assert r["start"] == f"{year}-01-10"
    assert r["end"] == cycle_by_label(year, n, 10).end.isoformat()  # not the month in progress
    assert r["limited_by"] is None

    assert authed.get(f"/api/progress/year?year={year - 1}").json()["year"] == year - 1
    assert authed.get("/api/progress/year?year=1999").status_code == 404


def test_year_empty(authed):
    r = authed.get("/api/progress/year")
    assert r.status_code == 200 and r.json()["years"] == [] and r.json()["months"] == []


def test_year_requires_login(client):
    assert client.get("/api/progress/year").status_code == 401
