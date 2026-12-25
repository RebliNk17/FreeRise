"""more categories: טיפוח, ילדים, חיות מחמד, מתנות ותרומות, with their merchant rules

An update only adds: existing names are kept as they are, and no transaction is filed again. The
new rules apply to new transactions; `freerise categorize-defaults` applies them to past ones, for
whoever wants that.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

NEW = ("טיפוח", "ילדים", "חיות מחמד", "מתנות ותרומות")


def upgrade() -> None:
    from freerise.categorize.default_rules import apply_defaults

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


def downgrade() -> None:
    pass  # ponytail: the categories may be in use by now; keeping them breaks nothing
