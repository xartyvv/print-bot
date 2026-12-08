from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import Settings
from bot.db.models import User
from bot.db.repositories import SettingKey, SettingsRepository
from bot.keyboards.client import (
    BTN_HELP,
    BTN_PETITION,
    BTN_SCAN,
    main_menu_keyboard,
)

router = Router(name="menu")


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext, current_user: User | None) -> None:
    await state.clear()
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return
    await message.answer("Главное меню:", reply_markup=main_menu_keyboard())


@router.message(F.text == BTN_SCAN)
async def menu_scan_stub(message: Message, current_user: User | None) -> None:
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return
    await message.answer(
        "📄 Раздел <b>«Скан»</b> будет добавлен на Этапе 4. Сейчас доступна печать документов."
    )


@router.message(F.text == BTN_PETITION)
async def menu_petition_stub(message: Message, current_user: User | None) -> None:
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return
    await message.answer(
        "📝 Раздел <b>«Ходатайство»</b> будет добавлен на Этапе 4. Сейчас доступна печать документов."
    )


@router.message(F.text == BTN_HELP)
async def menu_help(
    message: Message,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return
    settings_repo = SettingsRepository(session, config)
    help_text = await settings_repo.get(SettingKey.HELP_TEXT)
    await message.answer(
        f"❓ <b>Помощь</b>\n\n{html.escape(help_text)}\n\n"
        "Команды:\n"
        "/menu — главное меню\n"
        "/privacy — как мы храним данные\n"
        "/delete_me — удалить аккаунт и файлы"
    )
