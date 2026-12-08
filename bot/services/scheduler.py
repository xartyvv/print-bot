from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.config import Settings
from bot.db.models import utcnow
from bot.db.repositories import OrderRepository
from bot.services.orders import OrderService
from bot.services.pricing import format_rub

logger = logging.getLogger(__name__)


async def expire_unpaid_orders_once(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    config: Settings,
) -> int:
    async with session_factory() as session:
        order_repo = OrderRepository(session)
        order_service = OrderService(session, config)
        expired_orders = await order_repo.list_expired_unpaid(utcnow())
        count = 0
        notifications: list[tuple[int, str]] = []

        for order in expired_orders:
            refund = await order_service.expire_unpaid_order(order)
            count += 1
            if order.user is not None:
                text = f"⏰ Заказ №{order.id} автоматически отменён: прошло {config.payment_timeout_minutes} минут без оплаты."
                if refund > 0:
                    text += f"\nЗарезервированные {format_rub(refund)} возвращены на ваш баланс."
                notifications.append((order.user.telegram_id, text))

        await session.commit()

    for tg_id, text in notifications:
        try:
            await bot.send_message(tg_id, text)
        except Exception:
            logger.warning("Failed to notify user %s about expired order", tg_id)

    return count


async def run_expiration_loop(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    config: Settings,
    interval_seconds: int = 30,
) -> None:
    logger.info("Background order expiration worker started (interval=%ss)", interval_seconds)
    while True:
        try:
            expired_count = await expire_unpaid_orders_once(bot, session_factory, config)
            if expired_count:
                logger.info("Auto-cancelled %s expired unpaid order(s)", expired_count)
        except asyncio.CancelledError:
            logger.info("Background order expiration worker stopped")
            raise
        except Exception:
            logger.exception("Error in expiration worker loop")
        await asyncio.sleep(interval_seconds)
