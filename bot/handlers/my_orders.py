from __future__ import annotations

import html

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import Settings
from bot.db.models import User
from bot.db.repositories import OrderRepository
from bot.keyboards.client import (
    BTN_MY_ORDERS,
    client_order_detail_keyboard,
    main_menu_keyboard,
    my_orders_list_keyboard,
    step_nav_keyboard,
)
from bot.services.formatting import format_client_order_card
from bot.states.states import ClientProblemStates

router = Router(name="my_orders")


@router.message(F.text == BTN_MY_ORDERS)
async def menu_my_orders(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    await state.clear()
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return

    orders = list(await OrderRepository(session).list_user_orders(current_user.id, limit=10))
    if not orders:
        await message.answer("У вас пока нет заказов.")
        return

    await message.answer(
        "📦 <b>Ваши последние заказы:</b>",
        reply_markup=my_orders_list_keyboard(orders),
    )


@router.callback_query(F.data == "myorder:list")
async def cb_my_orders_list(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    if current_user is None:
        await callback.answer()
        return
    orders = list(await OrderRepository(session).list_user_orders(current_user.id, limit=10))
    if not orders:
        if callback.message:
            await callback.message.edit_text("У вас пока нет заказов.")
        await callback.answer()
        return
    if callback.message:
        await callback.message.edit_text(
            "📦 <b>Ваши последние заказы:</b>",
            reply_markup=my_orders_list_keyboard(orders),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("myorder:view:"))
async def cb_my_order_view(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    if current_user is None:
        await callback.answer()
        return
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id)
    if order is None or order.user_id != current_user.id:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            format_client_order_card(order),
            reply_markup=client_order_detail_keyboard(order),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("order:problem:"))
async def cb_order_problem(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    if current_user is None:
        await callback.answer()
        return
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id)
    if order is None or order.user_id != current_user.id:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    await state.set_state(ClientProblemStates.describe_problem)
    await state.update_data(order_id=order.id)
    if callback.message:
        await callback.message.edit_text(
            f"⚠️ Опишите проблему с заказом №{order.id} — сообщение сразу придёт администратору:",
            reply_markup=step_nav_keyboard(),
        )
    await callback.answer()


@router.message(ClientProblemStates.describe_problem)
async def msg_order_problem_text(
    message: Message,
    state: FSMContext,
    bot: Bot,
    config: Settings,
    current_user: User | None,
) -> None:
    if current_user is None:
        return
    data = await state.get_data()
    order_id = data.get("order_id")
    problem_text = (message.text or "").strip()
    if not problem_text:
        await message.answer("Напишите текст сообщения о проблеме.", reply_markup=step_nav_keyboard())
        return

    await state.clear()
    await bot.send_message(
        config.admin_id,
        f"⚠️ <b>Проблема с заказом №{order_id}</b>\n"
        f"От: {html.escape(current_user.full_name)} (гр. {html.escape(current_user.group_code)}, комн. {html.escape(current_user.room)})\n\n"
        f"{html.escape(problem_text)}",
    )
    await message.answer(
        "✅ Сообщение передано администратору. Он свяжется с вами в ближайшее время.",
        reply_markup=main_menu_keyboard(),
    )
