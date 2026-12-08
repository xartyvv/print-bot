from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Gender, User
from bot.db.repositories import OrderRepository
from bot.keyboards.client import (
    BTN_PROFILE,
    gender_keyboard,
    profile_keyboard,
    step_nav_keyboard,
)
from bot.services.files import safe_delete_file
from bot.services.formatting import GENDER_LABELS
from bot.services.pricing import format_rub
from bot.services.validation import validate_full_name, validate_group, validate_room
from bot.states.states import EditProfileStates

router = Router(name="profile")


def _format_profile(user: User) -> str:
    return (
        "👤 <b>Ваш профиль</b>\n\n"
        f"ФИО: <b>{html.escape(user.full_name)}</b>\n"
        f"Группа: <b>{html.escape(user.group_code)}</b>\n"
        f"Комната: <b>{html.escape(user.room)}</b>\n"
        f"Пол: <b>{GENDER_LABELS.get(user.gender, user.gender)}</b>\n"
        f"💰 Баланс в боте: <b>{format_rub(user.balance_kopecks)}</b>"
    )


@router.message(F.text == BTN_PROFILE)
async def menu_profile(message: Message, state: FSMContext, current_user: User | None) -> None:
    await state.clear()
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return
    await message.answer(_format_profile(current_user), reply_markup=profile_keyboard())


@router.callback_query(F.data.startswith("profile:edit:"))
async def cb_profile_edit(callback: CallbackQuery, state: FSMContext, current_user: User | None) -> None:
    if current_user is None:
        await callback.answer("Сначала зарегистрируйтесь (/start)", show_alert=True)
        return
    field = callback.data.split(":")[-1]
    if not callback.message:
        await callback.answer()
        return

    if field == "full_name":
        await state.set_state(EditProfileStates.full_name)
        await callback.message.edit_text("Введите новое <b>ФИО</b>:", reply_markup=step_nav_keyboard())
    elif field == "group_code":
        await state.set_state(EditProfileStates.group_code)
        await callback.message.edit_text("Введите новую <b>группу</b> (4 цифры):", reply_markup=step_nav_keyboard())
    elif field == "room":
        await state.set_state(EditProfileStates.room)
        await callback.message.edit_text("Введите новый номер <b>комнаты</b>:", reply_markup=step_nav_keyboard())
    elif field == "gender":
        await state.set_state(EditProfileStates.gender)
        await callback.message.edit_text("Выберите <b>пол</b>:", reply_markup=gender_keyboard(back_cb="flow:cancel"))
    await callback.answer()


@router.message(EditProfileStates.full_name)
async def msg_edit_full_name(message: Message, state: FSMContext, current_user: User | None) -> None:
    if current_user is None:
        return
    ok, result = validate_full_name(message.text or "")
    if not ok:
        await message.answer(f"❌ {result}", reply_markup=step_nav_keyboard())
        return
    current_user.full_name = result
    await state.clear()
    await message.answer("✅ ФИО обновлено.\n\n" + _format_profile(current_user), reply_markup=profile_keyboard())


@router.message(EditProfileStates.group_code)
async def msg_edit_group(message: Message, state: FSMContext, current_user: User | None) -> None:
    if current_user is None:
        return
    ok, result = validate_group(message.text or "")
    if not ok:
        await message.answer(f"❌ {result}", reply_markup=step_nav_keyboard())
        return
    current_user.group_code = result
    await state.clear()
    await message.answer("✅ Группа обновлена.\n\n" + _format_profile(current_user), reply_markup=profile_keyboard())


@router.message(EditProfileStates.room)
async def msg_edit_room(message: Message, state: FSMContext, current_user: User | None) -> None:
    if current_user is None:
        return
    ok, result = validate_room(message.text or "")
    if not ok:
        await message.answer(f"❌ {result}", reply_markup=step_nav_keyboard())
        return
    current_user.room = result
    await state.clear()
    await message.answer("✅ Комната обновлена.\n\n" + _format_profile(current_user), reply_markup=profile_keyboard())


@router.callback_query(EditProfileStates.gender, F.data.startswith("reg:gender:"))
async def cb_edit_gender(callback: CallbackQuery, state: FSMContext, current_user: User | None) -> None:
    if current_user is None:
        await callback.answer()
        return
    gender = callback.data.split(":")[-1]
    if gender in {Gender.MALE.value, Gender.FEMALE.value}:
        current_user.gender = gender
    await state.clear()
    if callback.message:
        await callback.message.edit_text("✅ Пол обновлён.\n\n" + _format_profile(current_user), reply_markup=profile_keyboard())
    await callback.answer()


@router.callback_query(F.data == "profile:delete_files")
async def cb_delete_my_files(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    if current_user is None:
        await callback.answer()
        return
    orders = await OrderRepository(session).list_user_orders_with_files(current_user.id)
    deleted = 0
    for order in orders:
        if safe_delete_file(order.file_path):
            deleted += 1
        order.file_path = None
    await callback.answer(f"Удалено файлов: {deleted}", show_alert=True)


@router.callback_query(F.data == "profile:delete_me_confirm")
async def cb_delete_me_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    if current_user is None:
        await callback.answer()
        return
    orders = await OrderRepository(session).list_user_orders_with_files(current_user.id)
    for order in orders:
        safe_delete_file(order.file_path)
        order.file_path = None
    await session.delete(current_user)
    await state.clear()
    if callback.message:
        await callback.message.edit_text("✅ Ваш аккаунт и все файлы удалены.")
        await callback.message.answer(
            "Чтобы начать заново, нажмите /start.",
            reply_markup=ReplyKeyboardRemove(),
        )
    await callback.answer()
