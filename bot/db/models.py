from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Gender(StrEnum):
    MALE = "male"
    FEMALE = "female"


class OrderType(StrEnum):
    PRINT = "print"
    SCAN = "scan"
    PETITION = "petition"


class PrintMode(StrEnum):
    NOW = "now"
    DEFERRED = "deferred"


class PaymentMethod(StrEnum):
    SBP = "sbp"
    BALANCE = "balance"
    YOOKASSA = "yookassa"
    PACKAGE = "package"


class OrderStatus(StrEnum):
    DRAFT = "draft"
    AWAITING_PRICE = "awaiting_price"
    AWAITING_PAYMENT = "awaiting_payment"
    PAYMENT_REVIEW = "payment_review"
    PAID = "paid"
    PRINTING = "printing"
    READY = "ready"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    NOT_PICKED_UP = "not_picked_up"


ACTIVE_DUPLICATE_STATUSES = {
    OrderStatus.DRAFT.value,
    OrderStatus.AWAITING_PRICE.value,
    OrderStatus.AWAITING_PAYMENT.value,
    OrderStatus.PAYMENT_REVIEW.value,
    OrderStatus.PAID.value,
    OrderStatus.PRINTING.value,
}

ACTIVE_PAYMENT_STATUSES = {
    OrderStatus.AWAITING_PAYMENT.value,
    OrderStatus.PAYMENT_REVIEW.value,
}


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    group_code: Mapped[str] = mapped_column(String(10), nullable=False)
    room: Mapped[str] = mapped_column(String(32), nullable=False)
    gender: Mapped[str] = mapped_column(String(10), nullable=False)
    balance_kopecks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    consent_accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    orders: Mapped[list[Order]] = relationship(back_populates="user")
    transactions: Mapped[list[BalanceTransaction]] = relationship(back_populates="user")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_status_expires_at", "status", "expires_at"),
        Index("ix_orders_user_file_hash", "user_id", "file_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    order_type: Mapped[str] = mapped_column(
        String(20), default=OrderType.PRINT.value, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), default=OrderStatus.DRAFT.value, nullable=False, index=True
    )
    print_mode: Mapped[str] = mapped_column(
        String(20), default=PrintMode.NOW.value, nullable=False
    )

    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    copies: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    duplex: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    original_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    telegram_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_large_file: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    receipt_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    base_price_kopecks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    balance_used_kopecks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payable_kopecks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unique_kopecks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payment_method: Mapped[str | None] = mapped_column(String(20), nullable=True)

    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    admin_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user: Mapped[User | None] = relationship(back_populates="orders")


class BalanceTransaction(Base):
    __tablename__ = "balance_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    amount_kopecks: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    user: Mapped[User] = relationship(back_populates="transactions")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
