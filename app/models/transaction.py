import uuid
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, sql_in

if TYPE_CHECKING:
    from app.models.tier import Tier


class TransactionStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    REFUNDED = "refunded"


class Transaction(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Payment for a tier."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(sql_in("status", TransactionStatus), name="status_valid"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, server_default=text("'RON'")
    )  # ISO 4217
    tier_purchased_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tiers.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text(f"'{TransactionStatus.PENDING.value}'"),
    )

    tier_purchased: Mapped["Tier"] = relationship()
