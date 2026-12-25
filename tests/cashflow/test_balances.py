from datetime import UTC, date, datetime
from decimal import Decimal

from freerise.cashflow.balances import balances
from freerise.cashflow.cycles import cycle_by_label
from freerise.models import Account, Balance, Credential, Transaction

TODAY = date(2026, 12, 25)
DEC = cycle_by_label(2026, 12, 10)


def _card(session, provider, balance, number="1111"):
    cred = Credential(provider=provider, label=provider, owner="o", secret_enc=b"s")
    a = Account(credential=cred, provider_account_id=number, kind="card", display_name="c")
    session.add(a)
    session.flush()
    session.add(Balance(account_id=a.id, as_of=datetime.now(UTC), balance=Decimal(balance)))
    session.flush()
    return a


def _charge(session, a, amount, processed, status="completed"):
    n = session.query(Transaction).count()
    session.add(
        Transaction(
            account_id=a.id,
            txn_key=f"t{n}",
            date=date(2026, 12, 12),
            processed_date=processed,
            amount=Decimal(amount),
            description="x",
            merchant_key="x",
            status=status,
            raw={},
        )
    )
    session.flush()


def test_max_upcoming_is_the_next_bill_not_all_credit_in_use(session):
    a = _card(session, "max", -9000)  # 1,300 now, the rest are later installments
    _charge(session, a, -700, date(2026, 12, 10))  # already billed
    _charge(session, a, -1000, date(2027, 1, 10))
    _charge(session, a, -200, date(2027, 1, 10))
    _charge(session, a, -100, date(2026, 12, 24), "pending")
    _charge(session, a, -4000, date(2027, 2, 10))
    b = balances(session, DEC, TODAY)
    assert b.upcoming_card_charges == 1300
    ((_, due, when),) = b.cards
    assert due == 1300 and when.date() == date(2027, 1, 10)


def test_max_without_a_dated_charge_ahead_keeps_the_reported_balance(session):
    a = _card(session, "max", -500)
    _charge(session, a, -700, date(2026, 12, 10))
    assert balances(session, DEC, TODAY).upcoming_card_charges == 500


def test_other_cards_report_their_next_bill(session):
    a = _card(session, "visa cal", -800)
    _charge(session, a, -50, date(2027, 1, 10))
    assert balances(session, DEC, TODAY).upcoming_card_charges == 800


def test_credit_is_not_a_charge(session):
    _card(session, "isracard", -300)
    _card(session, "amex", 1000, "2222")
    assert balances(session, DEC, TODAY).upcoming_card_charges == 0
