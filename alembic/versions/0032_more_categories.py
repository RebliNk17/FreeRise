"""more categories: טיפוח, ילדים, חיות מחמד, מתנות ותרומות, with their merchant rules

Existing names are kept as they are. Rows the defaults (or the card company's category) filed
are filed again, so past months compare with the coming ones; manual choices and the user's
own rules are never touched.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.orm import Session

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

NEW = ("טיפוח", "ילדים", "חיות מחמד", "מתנות ותרומות")


def upgrade() -> None:
    from freerise.categorize.default_rules import apply_defaults
    from freerise.categorize.pipeline import categorize_pending, recategorize_auto

    bind = op.get_bind()
    for name in NEW:
        bind.execute(
            sa.text(
                """INSERT INTO categories (name, "group", sort_order)
                   SELECT CAST(:n AS varchar), 'variable',
                          (SELECT coalesce(max(sort_order), 0) + 1 FROM categories)
                   WHERE NOT EXISTS (SELECT 1 FROM categories WHERE name = :n)"""
            ),
            {"n": name},
        )
    apply_defaults(bind)
    session = Session(bind=bind)
    recategorize_auto(session)
    categorize_pending(session)
    session.flush()


def downgrade() -> None:
    pass  # ponytail: the categories may be in use by now; keeping them breaks nothing
