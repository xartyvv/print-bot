from __future__ import annotations

from datetime import datetime
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bot.config import Settings
from bot.db.models import (
    ACTIVE_DUPLICATE_STATUSES,
    ACTIVE_PAYMENT_STATUSES,
    AppSetting,
    BalanceTransaction,
    Order,
    OrderStatus,
    User,
    utcnow,
)


class SettingKey:
    PRICE_PRINT_NOW_KOPECKS = "price_print_now_kopecks"
    PRICE_PRINT_DEFERRED_KOPECKS = "price_print_deferred_kopecks"
    PRICE_SCAN_MIN_KOPECKS = "price_scan_min_kopecks"
    PRICE_PETITION_KOPECKS = "price_petition_kopecks"

    SBP_BANK = "sbp_bank"
    SBP_PHONE = "sbp_phone"
    SBP_RECIPIENT = "sbp_recipient"

    HELP_TEXT = "help_text"

    ADMIN_IS_AVAILABLE = "admin_is_available"
    ADMIN_RETURN_TIME = "admin_return_time"
    ADMIN_DND = "admin_dnd"

    FEATURE_PACKAGES = "feature_packages"
    FEATURE_YOOKASSA = "feature_yookassa"


class SettingsRepository:
    def __init__(self, session: AsyncSession, config: Settings) -> None:
        self.session = session
        self.config = config

    def _defaults(self) -> dict[str, str]:
        return {
            SettingKey.PRICE_PRINT_NOW_KOPECKS: str(self.config.default_price_print_now * 100),
            SettingKey.PRICE_PRINT_DEFERRED_KOPECKS: str(
                self.config.default_price_print_deferred * 100
            ),
            SettingKey.PRICE_SCAN_MIN_KOPECKS: str(self.config.default_price_scan_min * 100),
            SettingKey.PRICE_PETITION_KOPECKS: str(self.config.default_price_petition * 100),
            SettingKey.SBP_BANK: self.config.default_sbp_bank,
            SettingKey.SBP_PHONE: self.config.default_sbp_phone,
            SettingKey.SBP_RECIPIENT: self.config.default_sbp_recipient,
            SettingKey.HELP_TEXT: self.config.default_help_text,
            SettingKey.ADMIN_IS_AVAILABLE: "1",
            SettingKey.ADMIN_RETURN_TIME: "",
            SettingKey.ADMIN_DND: "0",
            SettingKey.FEATURE_PACKAGES: "0",
            SettingKey.FEATURE_YOOKASSA: "0",
        }

    async def get(self, key: str) -> str:
        row = await self.session.get(AppSetting, key)
        if row is not None:
            return row.value
        return self._defaults().get(key, "")

    async def get_int(self, key: str) -> int:
        val = await self.get(key)
        return int(val) if val else 0

    async def get_bool(self, key: str) -> bool:
        val = await self.get(key)
        return val in {"1", "true", "True", "yes"}

    async def set(self, key: str, value: str) -> None:
        row = await self.session.get(AppSetting, key)
        if row is None:
            self.session.add(AppSetting(key=key, value=value))
        else:
            row.value = value
            row.updated_at = utcnow()
        await self.session.flush()

    async def ensure_defaults(self) -> None:
        defaults = self._defaults()
        existing_rows = await self.session.scalars(select(AppSetting))
        existing_keys = {row.key for row in existing_rows}
        for key, value in defaults.items():
            if key not in existing_keys:
                self.session.add(AppSetting(key=key, value=value))
        await self.session.flush()


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        return await self.session.scalar(select(User).where(User.telegram_id == telegram_id))

    async def get_by_id(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def create(
        self,
        telegram_id: int,
        full_name: str,
        group_code: str,
        room: str,
        gender: str,
    ) -> User:
        user = User(
            telegram_id=telegram_id,
            full_name=full_name,
            group_code=group_code,
            room=room,
            gender=gender,
            consent_accepted_at=utcnow(),
        )
        self.session.add(user)
        await self.session.flush()
        return user

    async def adjust_balance(
        self,
        user: User,
        amount_kopecks: int,
        reason: str,
        order_id: int | None = None,
    ) -> BalanceTransaction:
        user.balance_kopecks += amount_kopecks
        if user.balance_kopecks < 0:
            raise ValueError("Balance cannot become negative")
        tx = BalanceTransaction(
            user_id=user.id,
            order_id=order_id,
            amount_kopecks=amount_kopecks,
            reason=reason,
        )
        self.session.add(tx)
        await self.session.flush()
        return tx


class OrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, order_id: int, with_user: bool = False) -> Order | None:
        stmt = select(Order).where(Order.id == order_id)
        if with_user:
            stmt = stmt.options(selectinload(Order.user))
        return await self.session.scalar(stmt)

    async def list_user_orders(self, user_id: int, limit: int = 10) -> Sequence[Order]:
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .where(Order.status != OrderStatus.DRAFT.value)
            .order_by(Order.created_at.desc())
            .limit(limit)
        )
        return (await self.session.scalars(stmt)).all()

    async def list_user_orders_with_files(self, user_id: int) -> Sequence[Order]:
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .where(Order.file_path.is_not(None))
        )
        return (await self.session.scalars(stmt)).all()

    async def find_active_duplicate(self, user_id: int, file_hash: str) -> Order | None:
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .where(Order.file_hash == file_hash)
            .where(Order.status.in_(ACTIVE_DUPLICATE_STATUSES))
            .order_by(Order.created_at.desc())
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def list_active_payable_amounts(self) -> set[int]:
        stmt = (
            select(Order.payable_kopecks)
            .where(Order.status.in_(ACTIVE_PAYMENT_STATUSES))
            .where(Order.payable_kopecks > 0)
        )
        return set((await self.session.scalars(stmt)).all())

    async def list_expired_unpaid(self, now: datetime) -> Sequence[Order]:
        stmt = (
            select(Order)
            .options(selectinload(Order.user))
            .where(Order.status == OrderStatus.AWAITING_PAYMENT.value)
            .where(Order.expires_at.is_not(None))
            .where(Order.expires_at <= now)
        )
        return (await self.session.scalars(stmt)).all()

    async def list_admin_active_orders(self, limit: int = 20) -> Sequence[Order]:
        active = {
            OrderStatus.AWAITING_PRICE.value,
            OrderStatus.PAYMENT_REVIEW.value,
            OrderStatus.PAID.value,
            OrderStatus.PRINTING.value,
            OrderStatus.READY.value,
        }
        stmt = (
            select(Order)
            .options(selectinload(Order.user))
            .where(Order.status.in_(active))
            .order_by(Order.created_at.desc())
            .limit(limit)
        )
        return (await self.session.scalars(stmt)).all()
