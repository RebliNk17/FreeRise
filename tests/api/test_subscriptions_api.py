from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from freerise.api.deps import today
from freerise.crypto import encrypt_json
from freerise.forecast.next_cycle import add_months
from freerise.models import Account, Category, Credential, Transaction


def _seed(sf):
    with sf() as s:
        c = Credential(provider="max", label="Max", owner="o", secret_enc=encrypt_json({}))
        s.add(c)
        s.flush()
        a = Account(
            credential_id=c.id, provider_account_id="1234", kind="card", display_name="Max 1234"
        )
        s.add(a)
        s.flush()
        cats = {c.name: c.id for c in s.scalars(select(Category))}
        last = today() - timedelta(days=3)
        for key, cat, amounts, gone in (
            ("netflix", "דיגיטל", ("54.9", "54.9", "54.9", "69.9"), 0),
            ("spotify", "דיגיטל", (20, 20, 20, 20), 0),
            ("harel", "ביטוח", (450, 450, 450, 450), 0),
            ("old gym", "ספורט", (200, 200, 200, 200), 55),
        ):
            for i, amount in enumerate(amounts):
                d = add_months(last - timedelta(days=gone), i - 3)
                s.add(
                    Transaction(
                        account_id=a.id,
                        txn_key=f"{key}{i}",
                        date=d,
                        processed_date=d,
                        amount=-Decimal(amount),
                        description=key,
                        merchant_key=key,
                        category_id=cats[cat],
                        status="completed",
                        raw={},
                    )
                )
        s.commit()


def test_subscriptions(authed, sf):
    _seed(sf)
    authed.post("/api/recurring/detect")
    r = authed.get("/api/subscriptions").json()
    assert [x["label"] for x in r["subscriptions"]] == ["netflix", "spotify"]
    assert r["yearly"] == round((69.9 + 20) * 12, 2)
    assert [x["label"] for x in r["bills"]] == ["harel"] and r["bills_yearly"] == 5400
    assert [x["label"] for x in r["stopped"]] == ["old gym"]  # and in no total
    netflix, spotify = r["subscriptions"]
    assert netflix["rise"] == {
        "old": 54.9,
        "new": 69.9,
        "currency": "ILS",
        "since": (today() - timedelta(days=3)).isoformat(),
        "yearly": 180,
    }
    assert spotify["rise"] is None and spotify["account_label"].startswith("מקס")
    assert spotify["status"] == "confirmed" and not spotify["late"]
    assert r["stopped"][0]["late"]

    # "not a fixed charge" takes it off the screen
    authed.put(f"/api/recurring/{spotify['id']}", json={"status": "dismissed"})
    r = authed.get("/api/subscriptions").json()
    assert [x["label"] for x in r["subscriptions"]] == ["netflix"]


def test_refiling_a_subscription_keeps_it(authed, sf):
    _seed(sf)
    authed.post("/api/recurring/detect")

    def listed(label):
        r = authed.get("/api/subscriptions").json()
        return next((x["category_name"] for x in r["subscriptions"] if x["label"] == label), None)

    cats = {c["name"]: c["id"] for c in authed.get("/api/categories").json()}
    assert listed("spotify") == "דיגיטל"
    # the whole merchant, from any of its charges: there at once, without a sync
    [t, *_] = authed.get("/api/transactions?q=spotify").json()["items"]
    body = {"merchant_key": "spotify", "category_id": cats["פנאי"]}
    assert authed.put("/api/categories/merchant", json=body).json()["changed"] == 4
    assert listed("spotify") == "פנאי"
    # one charge moved between variable categories: still a subscription, filed by its latest
    url = f"/api/transactions/{t['id']}/category"
    authed.put(url, json={"category_id": cats["ספורט"], "remember": False})
    assert listed("spotify") == "ספורט"
    # "not a fixed expense"
    authed.put(url, json={"category_id": cats["קניות"], "remember": False, "not_fixed": True})
    assert listed("spotify") is None


def test_subscriptions_empty(authed):
    r = authed.get("/api/subscriptions")
    assert r.status_code == 200
    assert r.json() == {
        "yearly": 0,
        "subscriptions": [],
        "bills_yearly": 0,
        "bills": [],
        "stopped": [],
    }


def test_subscriptions_requires_login(client):
    assert client.get("/api/subscriptions").status_code == 401
