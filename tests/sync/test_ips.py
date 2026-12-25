import asyncio

from israeli_finance_scrapers.base.exceptions import ScraperErrorType
from israeli_finance_scrapers.models.bank import Account, AccountType, InstallmentsInfo
from israeli_finance_scrapers.models.bank import Transaction as IfsTxn
from israeli_finance_scrapers.models.result import ScrapingResult as IfsResult
from israeli_finance_scrapers.providers.cards.max import MaxScraper

from freerise.sync import ips
from freerise.sync.ips import IpsScraper
from freerise.sync.service import LOGIN_FAILURES


def _map(provider, *txns):
    acc = Account("4250", AccountType.CREDIT_CARD, txns=list(txns))
    return IpsScraper(provider, {})._map_account(acc).transactions


def _inst(ident, n, total=36, date="2026-01-15"):
    return IfsTxn(
        ident,
        date,
        "2026-10-11",
        -1200.0,
        "ILS",
        -100.0,
        "חנות",
        installments=InstallmentsInfo(n, total),
    )


def test_max_installments_keep_the_vendored_identity():
    # Same row the vendored engine stored: `${arn}_${n}`, dated on its own payment month.
    first, eighth = _map("max", _inst("A1", 1), _inst("A1", 8))
    assert (first.identifier, first.date) == ("A1_1", "2026-01-15")
    assert (eighth.identifier, eighth.date) == ("A1_8", "2026-08-15")


def test_isracard_installments_dated_like_the_vendored_engine():
    (t,) = _map("isracard", _inst("B2", 4, 12, "2026-06-20"))
    assert (t.identifier, t.date) == ("B2", "2026-09-20")


def test_cal_installments_dated_on_their_payment_month():
    # Cal dates every payment on the purchase; the vendored engine (and npm) moved each to its month.
    (t,) = _map("visa cal", _inst("31715007312", 4, 36, "2026-07-22"))
    assert (t.identifier, t.date) == ("31715007312", "2026-10-22")


def test_isracard_keys_on_the_web_api_voucher_number():
    raw = {"voucherNumber": 4321, "seqVoucherNumber": "0987654321"}
    t = IfsTxn("4321", "2026-10-17", "2026-11-10", -10.0, "USD", -37.5, "SHOP", raw_data=raw)
    assert [x.identifier for x in _map("isracard", t)] == ["987654321"]
    assert [x.identifier for x in _map("amex", t)] == ["987654321"]
    pending = IfsTxn("0012345678901", "2026-10-25", "2026-11-10", -50.0, "ILS", -50.0, "חנות")
    assert [x.identifier for x in _map("isracard", pending)] == ["0012345678901"]


def test_plain_charges_untouched():
    plain = IfsTxn("A1", "2026-08-28", "2026-10-11", -60.0, "ILS", -60.0, "ביטוח")
    (t,) = _map("max", plain)
    assert (t.identifier, t.date) == ("A1", "2026-08-28")


def test_card_balance_keeps_its_charge_date():
    # Saved as the balance's as_of: "לחיוב ב-10.11" on the accounts page.
    acc = Account("4984", AccountType.CREDIT_CARD, balance=-1713.08, balance_date="2026-11-10")
    r = IpsScraper("visa cal", {})._map_account(acc)
    assert (r.balance, r.balance_date) == (-1713.08, "2026-11-10")


def _max_raw(**raw):
    """A charge as Max's web API sends it, through the package's own mapping."""
    base = {
        "planName": "רגילה",
        "purchaseDate": "2026-12-20T00:00:00",
        "paymentDate": "2027-01-10T00:00:00",
        "merchantName": "TOKYO SHOP",
        "originalAmount": 10000,
        "originalCurrency": "JPY",
        "actualPaymentAmount": 195,
        "paymentCurrency": 376,
        "dealData": {"arn": "A9"},
    }
    (t,) = _map("max", MaxScraper._map_txn(base | raw))
    return t


def test_max_pending_foreign_charge_is_not_counted_in_its_own_currency():
    t = _max_raw(paymentDate=None, actualPaymentAmount=None, paymentCurrency=None)
    assert (t.charged_amount, t.original_amount, t.original_currency) == (0.0, -10000, "JPY")
    # Shekels still count while pending, and so does a foreign charge Max already converted.
    ils = _max_raw(paymentDate=None, actualPaymentAmount=None, originalCurrency="ILS")
    assert ils.charged_amount == -10000
    assert _max_raw(paymentDate=None).charged_amount == -195


def test_max_foreign_charge():
    t = _max_raw()
    assert (t.charged_amount, t.charged_currency, t.original_currency) == (-195, "ILS", "JPY")
    # Billed in dollars: reconciliation points these out by their currency.
    usd = _max_raw(
        originalAmount=12, originalCurrency="USD", actualPaymentAmount=12, paymentCurrency=840
    )
    assert (usd.charged_amount, usd.charged_currency) == (-12, "USD")


def test_max_balance_is_not_dated_on_the_charge_day():
    # It is all the credit in use, not what "לחיוב ב-10.1" would claim.
    acc = Account("1111", AccountType.CREDIT_CARD, balance=-8000.0, balance_date="2027-01-10")
    r = IpsScraper("max", {})._map_account(acc)
    assert (r.balance, r.balance_date) == (-8000.0, None)


def _scrape(monkeypatch, result):
    seen = {}

    class Inner:
        async def scrape(self):
            return result

    def create(key, creds, options):
        seen.update(key=key, options=options)
        return Inner()

    monkeypatch.setattr(ips, "create_ifs_scraper", create)
    return asyncio.run(IpsScraper("max", {}).scrape()), seen


def test_expired_password_is_a_login_failure(monkeypatch):
    # As a general error it would be retried on schedule instead of asking for a new password.
    failed = IfsResult(success=False, provider="max", error_type="CHANGE_PASSWORD")
    res, _ = _scrape(monkeypatch, failed)
    assert res.error_type.lower() in LOGIN_FAILURES


def test_every_package_error_type_is_mapped():
    assert {e.value for e in ScraperErrorType} <= ips._ERROR_MAP.keys()


def test_proxy_reaches_the_package(monkeypatch):
    ok = IfsResult(success=True, provider="max")
    monkeypatch.setenv("FREERISE_SCRAPER_PROXY", "http://u:p@proxy.example:3128")
    assert _scrape(monkeypatch, ok)[1]["options"].proxy == "http://u:p@proxy.example:3128"
    monkeypatch.setenv("FREERISE_SCRAPER_PROXY", "")
    assert _scrape(monkeypatch, ok)[1]["options"].proxy is None
