from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories import UserRepository


class UserContextMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        session: AsyncSession | None = data.get("session")
        tg_user = data.get("event_from_user")
        user = None
        if session is not None and tg_user is not None:
            user = await UserRepository(session).get_by_telegram_id(tg_user.id)

        data["current_user"] = user

        if user is not None and user.is_banned:
            if isinstance(event, Message):
                await event.answer("Доступ к боту ограничен администратором.")
                return None
            if isinstance(event, CallbackQuery):
                await event.answer("Доступ ограничен.", show_alert=True)
                return None

        return await handler(event, data)
