from __future__ import annotations

import hashlib
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject
from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class CallbackDebounceMiddleware(BaseMiddleware):
    """Prevents accidental double-clicks on inline buttons using Redis SET NX."""

    def __init__(self, redis: Redis | None = None, ttl_seconds: int = 2) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, CallbackQuery) or self.redis is None:
            return await handler(event, data)

        cb_data = event.data or ""
        # Allow fast +/- clicks on copies
        if cb_data.startswith("order:copies_step:"):
            return await handler(event, data)

        key_raw = f"{event.from_user.id}:{event.message.message_id if event.message else 0}:{cb_data}"
        key_hash = hashlib.sha1(key_raw.encode()).hexdigest()
        lock_key = f"cb_lock:{key_hash}"

        try:
            acquired = await self.redis.set(lock_key, "1", nx=True, ex=self.ttl_seconds)
        except Exception:
            logger.warning("Redis unavailable for callback debounce; proceeding")
            return await handler(event, data)

        if not acquired:
            await event.answer("Запрос уже обрабатывается…")
            return None

        return await handler(event, data)
