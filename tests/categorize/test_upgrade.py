"""Updating an existing install: migration 0032 adds categories and rules and changes nothing else."""

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select

from freerise.categorize.cli import apply_default_rules
from freerise.categorize.default_rules import apply_defaults
from freerise.categorize.pipeline import categorize_transaction
from freerise.models import Category, MerchantRule, Transaction

VERSIONS = Path(__file__).parents[2] / "alembic" / "versions"
NEW = ("טיפוח", "ילדים", "חיות מחמד", "מתנות ותרומות")


@pytest.fixture
def old_install(session, cat):
    """As version 1.4.2 left it: without the new categories, Sephora filed under shopping."""
    ids = [cat(n).id for n in NEW]
    session.execute(delete(MerchantRule).where(MerchantRule.category_id.in_(ids)))
    session.execute(delete(Category).where(Category.id.in_(ids)))
    session.add(
        MerchantRule(
            pattern="sephora", match="contains", category_id=cat("קניות").id, source="default"
        )
    )
    session.flush()
    session.expire_all()


def _update(session):
    spec = importlib.util.spec_from_file_location("m0032", VERSIONS / "0032_more_categories.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with Operations.context(MigrationContext.configure(session.connection())):
        m.upgrade()
    session.expire_all()


def _filed(session):
    return session.execute(
        select(Transaction.id, Transaction.category_id, Transaction.category_source).order_by(
            Transaction.id
        )
    ).all()


def _file(txn, category, source):
    txn.category_id, txn.category_source = category.id, source


def test_update_files_no_transaction_again(session, cat, mk_txn, old_install):
    pharmacy = cat("פארמה")
    _file(mk_txn("SEPHORA TLV"), cat("קניות"), "default")
    _file(mk_txn("סופר פארם"), pharmacy, "default")
    _file(mk_txn("NAILS BY DANA"), pharmacy, "provider")
    _file(mk_txn("ANIPET"), cat("קניות"), "manual")
    mk_txn("וטרינר כהן")  # not filed yet
    pharmacy.name = "בית מרקחת"  # renamed by the user
    session.flush()
    before = _filed(session)
    _update(session)
    assert _filed(session) == before

    # the new rules are for what comes next
    assert categorize_transaction(session, mk_txn("SEPHORA 2")) == (cat("טיפוח").id, "default")
    # and the renamed category still gets its merchants
    assert categorize_transaction(session, mk_txn("סופר פארם")) == (pharmacy.id, "default")


def test_own_category_with_a_built_in_name_and_another_group(session, cat, mk_txn, old_install):
    mine = Category(name="ילדים", group="fixed", sort_order=99)
    session.add(mine)
    session.flush()
    _update(session)
    assert cat("ילדים").group == "fixed"
    rules = select(func.count()).where(MerchantRule.category_id == mine.id)
    assert session.scalar(rules) == 0  # toy shops aren't their kindergarten
    assert categorize_transaction(session, mk_txn("BABY STAR")) == (None, None)
    assert apply_defaults(session) == (0, 0, 0)


def test_filing_the_past_again_never_empties_a_category(session, cat, mk_txn):
    """`freerise categorize-defaults`, after a built-in category was renamed."""
    pharmacy = cat("פארמה")
    by_rule, by_card = mk_txn("סופר פארם"), mk_txn("DR DANA")
    by_card.provider_category = "פארמה"
    _file(by_rule, pharmacy, "default")
    _file(by_card, pharmacy, "provider")
    pharmacy.name = "בית מרקחת"
    session.flush()
    apply_default_rules(session)
    assert by_rule.category_id == by_card.category_id == pharmacy.id
