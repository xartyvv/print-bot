from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from redis.asyncio import Redis

from bot.config import load_settings
from bot.db.repositories import SettingsRepository
from bot.db.session import create_engine_and_sessionmaker
from bot.handlers import admin, menu, my_orders, print_order, profile, start
from bot.middlewares.db import DbSessionMiddleware
from bot.middlewares.throttle import CallbackDebounceMiddleware
from bot.middlewares.user import UserContextMiddleware
from bot.services.scheduler import run_expiration_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    config = load_settings()
    config.files_dir.mkdir(parents=True, exist_ok=True)
    config.tmp_dir.mkdir(parents=True, exist_ok=True)

    engine, session_factory = create_engine_and_sessionmaker(config.database_url)
    redis = Redis.from_url(config.redis_url)
    storage = RedisStorage(redis=redis)

    # Ensure default settings exist in DB
    async with session_factory() as session:
        await SettingsRepository(session, config).ensure_defaults()
        await session.commit()

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=storage)
    dp["config"] = config

    dp.update.middleware(DbSessionMiddleware(session_factory))
    dp.update.middleware(UserContextMiddleware())
    dp.callback_query.middleware(CallbackDebounceMiddleware(redis=redis))

    dp.include_router(admin.router)
    dp.include_router(start.router)
    dp.include_router(print_order.router)
    dp.include_router(my_orders.router)
    dp.include_router(profile.router)
    dp.include_router(menu.router)

    expiration_task = asyncio.create_task(
        run_expiration_loop(bot, session_factory, config, interval_seconds=30)
    )

    logger.info("Bot starting polling...")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        expiration_task.cancel()
        try:
            await expiration_task
        except asyncio.CancelledError:
            pass
        await bot.session.close()
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
