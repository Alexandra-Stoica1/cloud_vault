"""tiers uuid primary key

Revision ID: fa27152ea206
Revises: 17a6ea9a8812
Create Date: 2026-12-07 17:15:57.815069+00:00

The tiers get a UUID key like every other table. The old text key (free, standard,
premium) moves to the unique column `type`, and the three foreign keys that stored it
(users.tier, subscriptions.tier, transactions.tier_purchased) become UUID columns filled
from the existing data.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fa27152ea206"
down_revision: str | Sequence[str] | None = "17a6ea9a8812"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, old text column, new uuid column) for every foreign key to tiers.
REFERENCES = [
    ("users", "tier", "tier_id"),
    ("subscriptions", "tier", "tier_id"),
    ("transactions", "tier_purchased", "tier_purchased_id"),
]


def upgrade() -> None:
    # 1. A UUID for every tier, next to the old text key.
    op.add_column(
        "tiers",
        sa.Column(
            "uuid",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
    )

    # 2. The new UUID columns, filled from the old text values.
    for table, old, new in REFERENCES:
        op.add_column(table, sa.Column(new, sa.UUID(), nullable=True))
        op.execute(
            f"UPDATE {table} SET {new} = tiers.uuid "
            f"FROM tiers WHERE tiers.id = {table}.{old}"
        )

    # 3. Drop the old foreign keys and text columns.
    op.drop_index("ix_users_tier", table_name="users")
    for table, old, _ in REFERENCES:
        op.drop_constraint(f"fk_{table}_{old}_tiers", table, type_="foreignkey")
        op.drop_column(table, old)

    # 4. The UUID becomes the key; the old key becomes the unique `type`.
    op.drop_constraint("pk_tiers", "tiers", type_="primary")
    op.alter_column("tiers", "id", new_column_name="type")
    op.alter_column("tiers", "uuid", new_column_name="id")
    op.create_primary_key("pk_tiers", "tiers", ["id"])
    op.create_unique_constraint("uq_tiers_type", "tiers", ["type"])

    # 5. The new columns are required and point to the new key.
    for table, _, new in REFERENCES:
        op.alter_column(table, new, nullable=False)
        op.create_foreign_key(f"fk_{table}_{new}_tiers", table, "tiers", [new], ["id"])
    op.create_index("ix_users_tier_id", "users", ["tier_id"])


def downgrade() -> None:
    # Back to the text key: the type becomes the id again.
    op.drop_index("ix_users_tier_id", table_name="users")
    for table, old, new in REFERENCES:
        op.drop_constraint(f"fk_{table}_{new}_tiers", table, type_="foreignkey")
        op.add_column(table, sa.Column(old, sa.String(20), nullable=True))
        op.execute(
            f"UPDATE {table} SET {old} = tiers.type "
            f"FROM tiers WHERE tiers.id = {table}.{new}"
        )
        op.drop_column(table, new)

    op.drop_constraint("uq_tiers_type", "tiers", type_="unique")
    op.drop_constraint("pk_tiers", "tiers", type_="primary")
    op.drop_column("tiers", "id")
    op.alter_column("tiers", "type", new_column_name="id")
    op.create_primary_key("pk_tiers", "tiers", ["id"])

    for table, old, _ in REFERENCES:
        op.alter_column(table, old, nullable=False)
        op.create_foreign_key(f"fk_{table}_{old}_tiers", table, "tiers", [old], ["id"])
    op.alter_column("users", "tier", server_default=sa.text("'free'"))
    op.create_index("ix_users_tier", "users", ["tier"])
