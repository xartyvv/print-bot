from __future__ import annotations

import html
import logging
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import Settings
from bot.db.repositories import OrderRepository
from bot.keyboards.admin import (
    admin_main_keyboard,
    admin_order_keyboard,
    admin_orders_list_keyboard,
)
from bot.keyboards.client import (
    draft_order_keyboard,
    sbp_payment_keyboard,
    step_nav_keyboard,
)
from bot.services.formatting import format_admin_order_card, format_draft_card
from bot.services.orders import OrderActionError, OrderService
from bot.services.pricing import format_rub
from bot.states.states import AdminOrderStates

logger = logging.getLogger(__name__)


class IsAdminFilter(BaseFilter):
    async def __call__(self, event: TelegramObject, config: Settings) -> bool:
        user = getattr(event, "from_user", None)
        return user is not None and user.id == config.admin_id


router = Router(name="admin")
router.message.filter(IsAdminFilter())
router.callback_query.filter(IsAdminFilter())


async def _refresh_admin_card(callback: CallbackQuery, order) -> None:
    if callback.message:
        await callback.message.edit_text(
            format_admin_order_card(order, order.user),
            reply_markup=admin_order_keyboard(order),
        )


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    active_orders = await OrderRepository(session).list_admin_active_orders(limit=20)
    await message.answer(
        f"🛠 <b>Панель администратора</b>\n\nАктивных заказов: <b>{len(active_orders)}</b>",
        reply_markup=admin_main_keyboard(),
    )


@router.callback_query(F.data == "admin:home")
async def cb_admin_home(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    active_orders = await OrderRepository(session).list_admin_active_orders(limit=20)
    if callback.message:
        await callback.message.edit_text(
            f"🛠 <b>Панель администратора</b>\n\nАктивных заказов: <b>{len(active_orders)}</b>",
            reply_markup=admin_main_keyboard(),
        )
    await callback.answer()


@router.callback_query(F.data == "admin:orders")
async def cb_admin_orders(callback: CallbackQuery, session: AsyncSession) -> None:
    orders = list(await OrderRepository(session).list_admin_active_orders(limit=20))
    if callback.message:
        if not orders:
            await callback.message.edit_text(
                "📋 Активных заказов сейчас нет.",
                reply_markup=admin_main_keyboard(),
            )
        else:
            await callback.message.edit_text(
                f"📋 <b>Активные заказы ({len(orders)}):</b>",
                reply_markup=admin_orders_list_keyboard(orders),
            )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:order:"))
async def cb_admin_order_view(callback: CallbackQuery, session: AsyncSession) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await _refresh_admin_card(callback, order)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:set_pages:"))
async def cb_admin_set_pages(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await state.set_state(AdminOrderStates.input_large_file_pages)
    await state.update_data(order_id=order.id)
    if callback.message:
        await callback.message.answer(
            f"🔢 Введите количество страниц для заказа №{order.id}:",
            reply_markup=step_nav_keyboard(),
        )
    await callback.answer()


@router.message(AdminOrderStates.input_large_file_pages)
async def msg_admin_set_pages(
    message: Message,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
) -> None:
    data = await state.get_data()
    order_id = data.get("order_id")
    order = (
        await OrderRepository(session).get_by_id(int(order_id), with_user=True)
        if order_id
        else None
    )
    if order is None:
        await state.clear()
        await message.answer("Заказ не найден.")
        return

    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("❌ Введите целое число страниц.", reply_markup=step_nav_keyboard())
        return

    try:
        await OrderService(session, config).set_large_file_pages(order, int(raw))
    except OrderActionError as exc:
        await message.answer(f"❌ {exc}", reply_markup=step_nav_keyboard())
        return

    await state.clear()
    await message.answer(
        f"✅ Для заказа №{order.id} установлено {order.pages} стр. ({format_rub(order.base_price_kopecks)}). "
        "Карточка отправлена клиенту."
    )
    if order.user is not None:
        try:
            await bot.send_message(
                order.user.telegram_id,
                "📄 Администратор посчитал страницы в вашем файле!\n\n"
                + format_draft_card(order, order.user),
                reply_markup=draft_order_keyboard(order),
            )
        except Exception:
            logger.warning("Failed to notify client for large file order %s", order.id)


@router.callback_query(F.data.startswith("admin:pay_ok:"))
async def cb_admin_pay_ok(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).confirm_payment(order, order.user)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await _refresh_admin_card(callback, order)
    if order.user is not None:
        msg = f"✅ Оплата по заказу №{order.id} подтверждена! Заказ передан в печать."
        if order.unique_kopecks > 0:
            msg += f"\n💰 Копейки ({format_rub(order.unique_kopecks)}) зачислены на ваш баланс."
        try:
            await bot.send_message(order.user.telegram_id, msg)
        except Exception:
            pass
    await callback.answer("Оплата подтверждена")


@router.callback_query(F.data.startswith("admin:pay_no:"))
async def cb_admin_pay_no(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).deny_payment(order)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await _refresh_admin_card(callback, order)
    if order.user is not None:
        try:
            await bot.send_message(
                order.user.telegram_id,
                f"⚠️ <b>Оплата по заказу №{order.id} пока не найдена.</b>\n"
                "Проверьте перевод или приложите чек (фото/PDF) кнопкой ниже.",
                reply_markup=sbp_payment_keyboard(order.id),
            )
        except Exception:
            pass
    await callback.answer("Клиент уведомлён")


@router.callback_query(F.data.startswith("admin:file:"))
async def cb_admin_send_file(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    caption = f"📎 Заказ №{order.id} ({order.pages or '?'} стр. × {order.copies}, {'двуст.' if order.duplex else 'одност.'})"
    if order.file_path and Path(order.file_path).exists():
        filename = f"order_{order.id}.pdf"
        await bot.send_document(
            callback.from_user.id,
            FSInputFile(order.file_path, filename=filename),
            caption=caption,
        )
        await callback.answer()
    elif order.telegram_file_id:
        await bot.send_document(callback.from_user.id, order.telegram_file_id, caption=caption)
        await callback.answer()
    else:
        await callback.answer("Файл уже удалён или недоступен", show_alert=True)


@router.callback_query(F.data.startswith("admin:printing:"))
async def cb_admin_printing(
    callback: CallbackQuery,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    try:
        await OrderService(session, config).start_printing(order)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await _refresh_admin_card(callback, order)
    await callback.answer("Статус: в печати")


@router.callback_query(F.data.startswith("admin:req_pdf:"))
async def cb_admin_request_pdf(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None or order.user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📎 Отправить PDF", callback_data=f"order:replace_pdf:{order.id}")]
        ]
    )
    try:
        await bot.send_message(
            order.user.telegram_id,
            f"📄 По заказу №{order.id} в Word-файле съехала вёрстка. "
            "Пожалуйста, сохраните документ в PDF и отправьте его сюда.",
            reply_markup=kb,
        )
        await callback.answer("Запрос PDF отправлен клиенту")
    except Exception:
        await callback.answer("Не удалось отправить сообщение клиенту", show_alert=True)


@router.callback_query(F.data.startswith("admin:reject:"))
async def cb_admin_reject(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        refund = await OrderService(session, config).reject_by_admin(order, order.user)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await _refresh_admin_card(callback, order)
    if order.user is not None:
        msg = f"🚫 Заказ №{order.id} отклонён администратором."
        if refund > 0:
            msg += f"\n💰 На ваш баланс возвращено: <b>{format_rub(refund)}</b>."
        try:
            await bot.send_message(order.user.telegram_id, msg)
        except Exception:
            pass
    await callback.answer("Заказ отклонён")


@router.callback_query(F.data.startswith("admin:ready:"))
async def cb_admin_ready(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).mark_ready(order)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await _refresh_admin_card(callback, order)
    if order.user is not None:
        try:
            await bot.send_message(
                order.user.telegram_id,
                f"🎉 <b>Заказ № {order.id} готов, можно забирать!</b>",
            )
        except Exception:
            pass
    await callback.answer("Клиент уведомлён о готовности")


@router.callback_query(F.data.startswith("admin:completed:"))
async def cb_admin_completed(
    callback: CallbackQuery,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).mark_completed(order)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await _refresh_admin_card(callback, order)
    await callback.answer("Отмечено как выдан")


@router.callback_query(F.data.startswith("admin:not_picked:"))
async def cb_admin_not_picked(
    callback: CallbackQuery,
    session: AsyncSession,
    config: Settings,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).mark_not_picked_up(order)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await _refresh_admin_card(callback, order)
    await callback.answer("Отмечено: не забрал")


@router.callback_query(F.data.startswith("admin:msg:"))
async def cb_admin_msg_client(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await OrderRepository(session).get_by_id(order_id, with_user=True)
    if order is None or order.user is None:
        await callback.answer("Клиент не найден", show_alert=True)
        return

    await state.set_state(AdminOrderStates.message_client)
    await state.update_data(order_id=order.id, target_tg_id=order.user.telegram_id)
    if callback.message:
        await callback.message.answer(
            f"✉️ Введите сообщение для клиента по заказу №{order.id}:",
            reply_markup=step_nav_keyboard(),
        )
    await callback.answer()


@router.message(AdminOrderStates.message_client)
async def msg_admin_send_to_client(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    data = await state.get_data()
    order_id = data.get("order_id")
    target_tg_id = data.get("target_tg_id")
    text = (message.text or "").strip()
    if not text or not target_tg_id:
        await message.answer("Введите текст сообщения.", reply_markup=step_nav_keyboard())
        return

    await state.clear()
    try:
        await bot.send_message(
            int(target_tg_id),
            f"💬 <b>Сообщение от администратора (заказ №{order_id}):</b>\n\n{html.escape(text)}",
        )
        await message.answer("✅ Сообщение отправлено клиенту.")
    except Exception:
        await message.answer("❌ Не удалось отправить сообщение клиенту (возможно, он заблокировал бота).")
