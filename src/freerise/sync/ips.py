"""Run banks, credit cards, and pension providers through `israeli-finance-scrapers`.

Maps the unified `ScrapingResult` (`Account` for banks/cards and `FundPolicy` for pensions/savings)
onto FreeRise's `ScrapingResult` / `AccountResult` models so all 8 pure-HTTP providers
(`onezero`, `pepper`, `visa cal`, `max`, `isracard`, `amex`, `hafenix`, `migdal`) run natively in
Python without launching a browser.
"""

from __future__ import annotations

import dataclasses
import json
import os
from collections.abc import Callable
from typing import Any

from israeli_finance_scrapers import (
    Account as IfsAccount,
)
from israeli_finance_scrapers import (
    FundPolicy,
)
from israeli_finance_scrapers import (
    ScraperOptions as IfsOptions,
)
from israeli_finance_scrapers import (
    create_scraper as create_ifs_scraper,
)
from israeli_finance_scrapers.utils import normalize_currency
from scraper import ScraperOptions, ScrapingResult
from scraper.models.account import AccountResult
from scraper.models.transaction import (
    InstallmentInfo,
    Transaction,
    TransactionStatus,
    TransactionType,
)
from scraper.utils.proxy import httpx_proxy
from scraper.utils.transactions import fix_installments

DEFAULT_PROVIDERS = "all"
# The vendored engine dated each installment on its own payment month (fix_installments);
# rows it stored must keep their date (and txn_key) when this engine scrapes them again.
SHIFT_INSTALLMENTS = {"max", "isracard", "amex", "visa cal"}

PROVIDERS: dict[str, str] = {
    "onezero": "onezero",
    "pepper": "pepper",
    "visa cal": "visa_cal",
    "max": "max",
    "isracard": "isracard",
    "amex": "amex",
    "hafenix": "haphoenix",
    "migdal": "migdal",
}

# Other logins the engine accepts besides `required_fields` (always the first method).
# The SMS ones get their code through `on_otp_request`, like OneZero/Pepper.
LOGIN_METHODS: dict[str, list[list[str]]] = {
    "visa cal": [["username", "password"], ["id", "card4Digits"], ["id", "bankAccountNum"]],
    "isracard": [["id", "card6Digits", "password"], ["id", "card6Digits"]],
    "amex": [["id", "card6Digits", "password"], ["id", "card6Digits"]],
}

_ERROR_MAP: dict[str, str] = {
    "INVALID_CREDENTIALS": "INVALID_PASSWORD",
    "INVALID_PASSWORD": "INVALID_PASSWORD",
    "INVALID_OTP": "INVALID_OTP",
    "OTP_CANCELED": "GENERAL_ERROR",
    "OTP_TIMEOUT": "OTP_TIMEOUT",
    "ACCOUNT_BLOCKED": "ACCOUNT_BLOCKED",
    "CHANGE_PASSWORD": "CHANGE_PASSWORD",
    "TOKEN_EXPIRED": "INVALID_PASSWORD",
    "NETWORK_ERROR": "GENERAL_ERROR",
    "PROVIDER_ERROR": "GENERAL_ERROR",
    "PARSING_ERROR": "GENERAL_ERROR",
    "INIT_ERROR": "GENERAL_ERROR",
    "GENERAL_ERROR": "GENERAL_ERROR",
}

_STAGES: dict[str, str] = {
    "initializing": "initializing",
    "logging_in": "logging in",
    "login_success": "fetching data",
    "fetching_data": "fetching data",
}


def enabled(provider: str) -> bool:
    if provider in ("hafenix", "migdal"):
        return True
    chosen = {
        p.strip() for p in os.environ.get("FREERISE_IFS_PROVIDERS", DEFAULT_PROVIDERS).split(",")
    }
    on = provider in chosen or "all" in chosen
    return provider in PROVIDERS and on and f"-{provider}" not in chosen


class IpsScraper:
    """Adapter around `israeli_finance_scrapers.BaseScraper` matching FreeRise's `BaseScraper`."""

    def __init__(
        self,
        provider: str,
        credentials: dict[str, Any],
        options: ScraperOptions | None = None,
    ) -> None:
        self.provider_name = provider
        self.credentials = credentials
        self.options = options or ScraperOptions()
        self.on_otp_request: Callable[[], Any] | None = None
        self.on_progress: Callable[[str], None] | None = None
        self.refreshed_otp_long_term_token: str | None = None

    async def scrape(self) -> ScrapingResult:
        ifs_key = PROVIDERS[self.provider_name]
        start_dt = getattr(self.options, "start_date", None)
        start_str = (
            start_dt.isoformat()
            if hasattr(start_dt, "isoformat")
            else (str(start_dt) if start_dt else None)
        )
        ifs_opts = IfsOptions(
            start_date=start_str,
            timeout=float(getattr(self.options, "timeout", 60.0) or 60.0),
            proxy=httpx_proxy(),
        )
        inner = create_ifs_scraper(ifs_key, self.credentials, ifs_opts)
        inner.on_otp_request = self.on_otp_request
        if self.on_progress:
            inner.on_progress = lambda st: self.on_progress(_STAGES.get(st, st))

        res = await inner.scrape()
        if res.long_term_token and res.long_term_token != self.credentials.get("otpLongTermToken"):
            self.refreshed_otp_long_term_token = res.long_term_token

        if not res.success:
            err_key = str(res.error_type or "GENERAL_ERROR")
            return ScrapingResult(
                success=False,
                error_type=_ERROR_MAP.get(err_key, "GENERAL_ERROR"),
                error_message=res.error_message,
            )

        if res.funds:
            # Phoenix puts the whole portfolio's history on every fund: no fund's own balance, but
            # the funds' sum. Kept apart as portfolio_history (pension/returns.py gains it as a group).
            hist = [tuple((p.date, p.balance) for p in f.balance_history) for f in res.funds]
            shared = {h for h in hist if h and hist.count(h) > 1}
            accounts = [
                self._map_fund(f, keep_history=h not in shared) for f, h in zip(res.funds, hist)
            ]
        else:
            accounts = [self._map_account(a) for a in res.accounts]
        return ScrapingResult(success=True, accounts=accounts)

    def _identifier(self, t, inst: InstallmentInfo | None) -> str | None:
        seq = str((t.raw_data or {}).get("seqVoucherNumber") or "").strip()
        if self.provider_name in ("isracard", "amex") and seq.isdigit() and int(seq):
            # The web API's voucherNumberRatz, which the vendored engine keyed on (int-normalised);
            # the package's pick, `voucherNumber`, is a short number the web API never sent.
            return str(int(seq))
        if t.identifier is None:
            return None
        if self.provider_name == "max" and inst:
            return f"{t.identifier}_{inst.number}"  # the vendored (and npm) Max `${arn}_${n}`
        return str(t.identifier)

    def _charged(self, t, account_currency: str) -> tuple[float, str]:
        """(amount, currency) of the charge itself."""
        raw = t.raw_data or {}
        if self.provider_name != "max":
            return t.charged_amount, account_currency
        # A pending foreign purchase has no shekel amount yet; the package falls back to the
        # original one, which would count ¥10,000 as ₪10,000. ₪0 until Max converts it.
        if (
            t.status.value == "pending"
            and (t.original_currency or account_currency) != account_currency
            and not raw.get("actualPaymentAmount")
        ):
            return 0.0, account_currency
        return t.charged_amount, normalize_currency(
            raw.get("paymentCurrency"), default=account_currency
        )

    def _map_account(self, a: IfsAccount) -> AccountResult:
        txns: list[Transaction] = []
        for t in a.txns:
            inst = (
                InstallmentInfo(number=t.installments.number, total=t.installments.total)
                if t.installments is not None
                else None
            )
            t_type = (
                TransactionType.INSTALLMENTS
                if (t.type.value == "installments" or inst is not None)
                else TransactionType.NORMAL
            )
            t_status = (
                TransactionStatus.PENDING
                if t.status.value == "pending"
                else TransactionStatus.COMPLETED
            )
            bdate = t.date[:10] if t.date else ""
            pdate = (t.processed_date[:10] if t.processed_date else bdate) or bdate
            charged, charged_currency = self._charged(t, a.currency or "ILS")
            txns.append(
                Transaction(
                    type=t_type,
                    status=t_status,
                    date=bdate,
                    processed_date=pdate,
                    original_amount=t.original_amount,
                    original_currency=t.original_currency or a.currency or "ILS",
                    charged_amount=charged,
                    charged_currency=charged_currency,
                    description=t.description,
                    memo=t.memo,
                    identifier=self._identifier(t, inst),
                    installments=inst,
                    category=t.category,
                )
            )
        if self.provider_name in SHIFT_INSTALLMENTS:
            txns = fix_installments(txns)
        return AccountResult(
            account_number=a.account_number,
            transactions=txns,
            balance=a.balance,
            # A card's coming charge day (YYYY-MM-DD), when the provider gives one. Max's balance is
            # all the credit in use (later installments too), not what is charged on that day.
            balance_date=None if self.provider_name == "max" else a.balance_date,
            card_frame=a.credit_limit,
        )

    def _map_fund(self, f: FundPolicy, keep_history: bool = True) -> AccountResult:
        tracks = [
            {
                "name": t.name,
                "yield_pct": t.yield_ytd_pct or 0.0,
                "allocation_pct": t.allocation_pct or 0.0,
                "sum": t.balance or 0.0,
            }
            for t in f.tracks
        ]
        covers = [
            {
                "title": c.title,
                "desc": c.description or "",
                "amount": c.insured_amount or c.monthly_cost or 0.0,
            }
            for c in f.insurance_covers
        ]
        transactions: list[Transaction] = []
        # Transaction has no room for these; ingest merges them into FundDeposit.raw["details"].
        deposit_details = {
            f"{dep.date}|{dep.total_amount:.2f}": {
                "salary_month": dep.salary_month,
                "employer": dep.employer_name,
                "employee_amount": dep.employee_amount,
                "employer_amount": dep.employer_amount,
                "compensation_amount": dep.compensation_amount,
                "disability_amount": dep.disability_amount,
                "insured_salary": dep.insured_salary,
            }
            for dep in f.deposits
        }
        for dep in f.deposits:
            memo_parts: list[str] = []
            if dep.employee_amount:
                memo_parts.append(f"עובד: {dep.employee_amount:.2f}")
            if dep.employer_amount:
                memo_parts.append(f"מעסיק: {dep.employer_amount:.2f}")
            if dep.compensation_amount:
                memo_parts.append(f"פיצויים: {dep.compensation_amount:.2f}")
            transactions.append(
                Transaction(
                    type=TransactionType.NORMAL,
                    status=TransactionStatus.COMPLETED,
                    date=dep.date,
                    processed_date=dep.date,
                    original_amount=dep.total_amount,
                    original_currency=f.currency or "ILS",
                    charged_amount=dep.total_amount,
                    charged_currency=f.currency or "ILS",
                    description=dep.description
                    or (f"הפקדה - {dep.employer_name}" if dep.employer_name else "הפקדה"),
                    identifier=dep.identifier,
                    memo=" / ".join(memo_parts) if memo_parts else None,
                )
            )

        balance_date = f.balance_date or f.data_as_of_date or ""
        history = [
            {"date": p.date, "balance": p.balance} for p in f.balance_history if keep_history
        ]
        if not history and balance_date:
            history = [{"date": balance_date, "balance": f.balance}]

        details: dict[str, Any] = {
            "manufacturer": f.manufacturer,
            "employer": f.employer_name,
            "establishment_date": f.establishment_date,
            "start_date": f.start_date,
            "portfolio_history": None
            if keep_history
            else [{"date": p.date, "balance": p.balance} for p in f.balance_history],
            "liquid_balance": f.liquid_balance,
            "taxable_balance": f.taxable_balance,
            "investment_expense_pct": f.fees.investment_expense_pct,
            "insurance_covers": [dataclasses.asdict(c) for c in f.insurance_covers],
            "yearly_movements": [
                {k: v for k, v in dataclasses.asdict(y).items() if k != "items"}
                for y in f.yearly_movements
            ],
            **(f.extra or {}),
        }

        return AccountResult(
            account_number=f.policy_id,
            transactions=transactions,
            balance=f.balance,
            balance_date=balance_date or None,
            metadata={
                "provider": self.provider_name,
                "policy_id": f.policy_id,
                "policy_type": f.product_type.value,
                "pension_type": f.pension_type.value if f.pension_type else None,
                "account_name": f.name,
                "balance": f.balance,
                "balance_date": balance_date,
                "investment_tracks": json.dumps(tracks, ensure_ascii=False),
                "commission_deposits_pct": f.fees.from_deposit_pct,
                "commission_savings_pct": f.fees.from_savings_pct,
                "insurance_covers": json.dumps(covers, ensure_ascii=False) if covers else None,
                "liquidity_date": f.liquidity_date,
                "balance_history": history or None,
                "details": json.dumps(details, ensure_ascii=False),
                "deposit_details": deposit_details,
            },
        )
