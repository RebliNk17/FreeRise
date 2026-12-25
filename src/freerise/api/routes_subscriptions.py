from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from freerise.accounts import account_labels
from freerise.api.deps import DB, today
from freerise.forecast.subscriptions import Subscription, subscriptions

router = APIRouter()


class PriceRiseOut(BaseModel):
    """old, new: in the merchant's currency."""

    old: float
    new: float
    currency: str
    since: date  # the first charge at the new price
    yearly: float  # shekels it adds a year


class SubscriptionOut(BaseModel):
    id: int  # of the recurring item: PUT /recurring/{id} dismisses it
    merchant_key: str
    label: str
    category_name: str | None
    cadence: str
    status: Literal["pending", "confirmed"]  # to put back after a dismissal
    amount: float  # one charge
    estimated: bool  # it changes from bill to bill: the past year's average
    yearly: float
    last_date: date
    next_date: date
    late: bool  # it should have come already
    account_label: str | None
    rise: PriceRiseOut | None  # in the past year


class SubscriptionsOut(BaseModel):
    """Every list: the most expensive a year first."""

    yearly: float  # the subscriptions
    subscriptions: list[SubscriptionOut]
    bills_yearly: float
    bills: list[SubscriptionOut]  # the other fixed charges
    stopped: list[SubscriptionOut]  # not charged lately; in no total


def _out(x: Subscription, labels: dict[int, str]) -> SubscriptionOut:
    rise = x.rise and PriceRiseOut(
        old=x.rise.old,
        new=x.rise.new,
        currency=x.rise.currency,
        since=x.rise.since,
        yearly=x.rise_yearly,
    )
    return SubscriptionOut(
        account_label=labels.get(x.account_id),
        late=x.next_date < today(),
        rise=rise,
        **{f: getattr(x, f) for f in SubscriptionOut.model_fields if f not in _OWN},
    )


_OWN = {"account_label", "late", "rise"}


@router.get("/subscriptions")
def list_subscriptions(db: DB) -> SubscriptionsOut:
    items, labels = subscriptions(db, today()), account_labels(db)
    live = [x for x in items if not x.stopped]
    subs = [x for x in live if x.kind == "subscription"]
    bills = [x for x in live if x.kind == "bill"]
    return SubscriptionsOut(
        yearly=sum(x.yearly for x in subs),
        subscriptions=[_out(x, labels) for x in subs],
        bills_yearly=sum(x.yearly for x in bills),
        bills=[_out(x, labels) for x in bills],
        stopped=[_out(x, labels) for x in items if x.stopped],
    )
