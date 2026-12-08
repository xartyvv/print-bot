from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Gender, User
from bot.db.repositories import UserRepository
from bot.keyboards.client import (
    consent_keyboard,
    delete_me_confirm_keyboard,
    gender_keyboard,
    main_menu_keyboard,
    registration_confirm_keyboard,
    step_nav_keyboard,
)
from bot.services.formatting import GENDER_LABELS
from bot.services.validation import (
    detect_gender_from_full_name,
    validate_full_name,
    validate_group,
    validate_room,
)
from bot.states.states import RegistrationStates

router = Router(name="start")

CONSENT_TEXT = (
    "👋 <b>Добро пожаловать в бот печати!</b>\n\n"
    "Для оформления заказов нам понадобятся ваши ФИО, номер группы и комната.\n"
    "Файлы печати удаляются автоматически через 24 часа после выдачи, "
    "а в любой момент вы можете удалить свои файлы или аккаунт (/privacy, /delete_me).\n\n"
    "Нажимая «Согласен», вы даёте согласие на обработку этих данных и получение уведомлений по заказам и рассылок."
)

PRIVACY_TEXT = (
    "🔒 <b>Политика хранения данных</b>\n\n"
    "Мы храним только ваш Telegram ID, ФИО, номер группы и комнату.\n"
    "• Файлы печати удаляются через 24 часа после выдачи (отменённые — сразу).\n"
    "• Сканы удаляются сразу после отправки.\n"
    "• Чеки об оплате хранятся 30 дней.\n"
    "• Записи о заказах обезличиваются через год.\n\n"
    "Вы можете удалить свои файлы в разделе «Профиль» или полностью удалить аккаунт командой /delete_me."
)


async def _show_reg_confirm(target: Message | CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    gender_text = GENDER_LABELS.get(data.get("gender", ""), "Не указан")
    text = (
        "📋 <b>Проверьте ваши данные:</b>\n\n"
        f"ФИО: <b>{html.escape(data['full_name'])}</b>\n"
        f"Группа: <b>{html.escape(data['group_code'])}</b>\n"
        f"Комната: <b>{html.escape(data['room'])}</b>\n"
        f"Пол: <b>{gender_text}</b>\n\n"
        "Всё верно?"
    )
    await state.set_state(RegistrationStates.confirm)
    if isinstance(target, CallbackQuery) and target.message:
        await target.message.edit_text(text, reply_markup=registration_confirm_keyboard())
    elif isinstance(target, Message):
        await target.answer(text, reply_markup=registration_confirm_keyboard())


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, current_user: User | None) -> None:
    await state.clear()
    if current_user is not None:
        await message.answer(
            f"С возвращением, {html.escape(current_user.full_name)}! Выберите действие в меню:",
            reply_markup=main_menu_keyboard(),
        )
        return

    await state.set_state(RegistrationStates.consent)
    await message.answer(CONSENT_TEXT, reply_markup=consent_keyboard())


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    await message.answer(PRIVACY_TEXT)


@router.message(Command("delete_me"))
async def cmd_delete_me(message: Message, current_user: User | None) -> None:
    if current_user is None:
        await message.answer("Ваш профиль ещё не зарегистрирован.")
        return
    await message.answer(
        "⚠️ Вы уверены, что хотите удалить свой аккаунт и все загруженные файлы?\n"
        "Неиспользованный баланс также будет удалён.",
        reply_markup=delete_me_confirm_keyboard(),
    )


@router.callback_query(F.data == "flow:cancel")
async def cb_flow_cancel(callback: CallbackQuery, state: FSMContext, current_user: User | None) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_text("Действие отменено.")
    if current_user is not None and callback.message:
        await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())
    await callback.answer()


@router.callback_query(RegistrationStates.consent, F.data == "reg:consent_yes")
async def cb_reg_consent(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(RegistrationStates.full_name)
    if callback.message:
        await callback.message.edit_text(
            "Шаг 1/3. Введите ваше <b>ФИО</b> полностью (например: <i>Иванов Иван Иванович</i>):",
            reply_markup=step_nav_keyboard(back_cb="reg:back_consent"),
        )
    await callback.answer()


@router.callback_query(F.data == "reg:back_consent")
async def cb_reg_back_consent(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(RegistrationStates.consent)
    if callback.message:
        await callback.message.edit_text(CONSENT_TEXT, reply_markup=consent_keyboard())
    await callback.answer()


@router.message(RegistrationStates.full_name)
async def msg_reg_full_name(message: Message, state: FSMContext) -> None:
    ok, result = validate_full_name(message.text or "")
    if not ok:
        await message.answer(f"❌ {result}", reply_markup=step_nav_keyboard(back_cb="reg:back_consent"))
        return

    data = await state.get_data()
    detected_gender = detect_gender_from_full_name(result)
    await state.update_data(full_name=result)
    if detected_gender is not None:
        await state.update_data(gender=detected_gender.value)

    if data.get("editing_field") == "full_name":
        await state.update_data(editing_field=None)
        if detected_gender is None and not data.get("gender"):
            await state.set_state(RegistrationStates.gender)
            await message.answer("Укажите ваш пол (нужно для оформления ходатайств):", reply_markup=gender_keyboard("reg:back_confirm"))
            return
        await _show_reg_confirm(message, state)
        return

    await state.set_state(RegistrationStates.group_code)
    await message.answer(
        "Шаг 2/3. Введите номер вашей <b>группы</b> (ровно 4 цифры, например: <i>4376</i>):",
        reply_markup=step_nav_keyboard(back_cb="reg:back_full_name"),
    )


@router.callback_query(F.data == "reg:back_full_name")
async def cb_reg_back_full_name(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(RegistrationStates.full_name)
    if callback.message:
        await callback.message.edit_text(
            "Шаг 1/3. Введите ваше <b>ФИО</b> полностью (например: <i>Иванов Иван Иванович</i>):",
            reply_markup=step_nav_keyboard(back_cb="reg:back_consent"),
        )
    await callback.answer()


@router.message(RegistrationStates.group_code)
async def msg_reg_group(message: Message, state: FSMContext) -> None:
    ok, result = validate_group(message.text or "")
    if not ok:
        await message.answer(f"❌ {result}", reply_markup=step_nav_keyboard(back_cb="reg:back_full_name"))
        return

    data = await state.get_data()
    await state.update_data(group_code=result)
    if data.get("editing_field") == "group_code":
        await state.update_data(editing_field=None)
        await _show_reg_confirm(message, state)
        return

    await state.set_state(RegistrationStates.room)
    await message.answer(
        "Шаг 3/3. Введите номер вашей <b>комнаты</b> (например: <i>412</i>):",
        reply_markup=step_nav_keyboard(back_cb="reg:back_group"),
    )


@router.callback_query(F.data == "reg:back_group")
async def cb_reg_back_group(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(RegistrationStates.group_code)
    if callback.message:
        await callback.message.edit_text(
            "Шаг 2/3. Введите номер вашей <b>группы</b> (ровно 4 цифры, например: <i>4376</i>):",
            reply_markup=step_nav_keyboard(back_cb="reg:back_full_name"),
        )
    await callback.answer()


@router.message(RegistrationStates.room)
async def msg_reg_room(message: Message, state: FSMContext) -> None:
    ok, result = validate_room(message.text or "")
    if not ok:
        await message.answer(f"❌ {result}", reply_markup=step_nav_keyboard(back_cb="reg:back_group"))
        return

    await state.update_data(room=result)
    data = await state.get_data()
    if data.get("editing_field") == "room":
        await state.update_data(editing_field=None)
        await _show_reg_confirm(message, state)
        return

    if data.get("gender"):
        await _show_reg_confirm(message, state)
    else:
        await state.set_state(RegistrationStates.gender)
        await message.answer(
            "Укажите ваш <b>пол</b> (нужно для корректного склонения ходатайств):",
            reply_markup=gender_keyboard("reg:back_room"),
        )


@router.callback_query(F.data == "reg:back_room")
async def cb_reg_back_room(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(RegistrationStates.room)
    if callback.message:
        await callback.message.edit_text(
            "Шаг 3/3. Введите номер вашей <b>комнаты</b> (например: <i>412</i>):",
            reply_markup=step_nav_keyboard(back_cb="reg:back_group"),
        )
    await callback.answer()


@router.callback_query(F.data == "reg:back_confirm")
async def cb_reg_back_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(editing_field=None)
    await _show_reg_confirm(callback, state)
    await callback.answer()


@router.callback_query(RegistrationStates.gender, F.data.startswith("reg:gender:"))
async def cb_reg_gender(callback: CallbackQuery, state: FSMContext) -> None:
    gender = callback.data.split(":")[-1]
    if gender not in {Gender.MALE.value, Gender.FEMALE.value}:
        await callback.answer("Некорректный выбор", show_alert=True)
        return
    await state.update_data(gender=gender, editing_field=None)
    await _show_reg_confirm(callback, state)
    await callback.answer()


@router.callback_query(RegistrationStates.confirm, F.data.startswith("reg:edit:"))
async def cb_reg_edit_field(callback: CallbackQuery, state: FSMContext) -> None:
    field = callback.data.split(":")[-1]
    await state.update_data(editing_field=field)
    if not callback.message:
        await callback.answer()
        return

    if field == "full_name":
        await state.set_state(RegistrationStates.full_name)
        await callback.message.edit_text("Введите исправленное <b>ФИО</b>:", reply_markup=step_nav_keyboard("reg:back_confirm"))
    elif field == "group_code":
        await state.set_state(RegistrationStates.group_code)
        await callback.message.edit_text("Введите исправленную <b>группу</b> (4 цифры):", reply_markup=step_nav_keyboard("reg:back_confirm"))
    elif field == "room":
        await state.set_state(RegistrationStates.room)
        await callback.message.edit_text("Введите исправленный номер <b>комнаты</b>:", reply_markup=step_nav_keyboard("reg:back_confirm"))
    elif field == "gender":
        await state.set_state(RegistrationStates.gender)
        await callback.message.edit_text("Выберите <b>пол</b>:", reply_markup=gender_keyboard("reg:back_confirm"))
    await callback.answer()


@router.callback_query(RegistrationStates.confirm, F.data == "reg:confirm")
async def cb_reg_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    if current_user is not None:
        await state.clear()
        if callback.message:
            await callback.message.edit_text("Вы уже зарегистрированы.")
            await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())
        await callback.answer()
        return

    data = await state.get_data()
    user_repo = UserRepository(session)
    user = await user_repo.create(
        telegram_id=callback.from_user.id,
        full_name=data["full_name"],
        group_code=data["group_code"],
        room=data["room"],
        gender=data.get("gender", Gender.MALE.value),
    )
    await state.clear()
    if callback.message:
        await callback.message.edit_text(
            f"✅ Регистрация завершена, <b>{html.escape(user.full_name)}</b>!"
        )
        await callback.message.answer(
            "Выберите нужный раздел в меню ниже:",
            reply_markup=main_menu_keyboard(),
        )
    await callback.answer()
