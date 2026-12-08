from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.db.models import Order, OrderStatus


def admin_main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📋 Активные заказы", callback_data="admin:orders")],
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="admin:home")],
        ]
    )


def admin_orders_list_keyboard(orders: list[Order]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for order in orders:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"№{order.id} · {order.status}",
                    callback_data=f"admin:order:{order.id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ В админку", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_order_keyboard(order: Order) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    if order.status == OrderStatus.AWAITING_PRICE.value:
        rows.append(
            [InlineKeyboardButton(text="🔢 Указать кол-во страниц", callback_data=f"admin:set_pages:{order.id}")]
        )
        rows.append([InlineKeyboardButton(text="🚫 Отклонить", callback_data=f"admin:reject:{order.id}")])
    elif order.status == OrderStatus.PAYMENT_REVIEW.value:
        rows.append(
            [
                InlineKeyboardButton(text="✅ Оплата получена", callback_data=f"admin:pay_ok:{order.id}"),
                InlineKeyboardButton(text="❌ Оплаты нет", callback_data=f"admin:pay_no:{order.id}"),
            ]
        )
        rows.append([InlineKeyboardButton(text="📎 Файл", callback_data=f"admin:file:{order.id}")])
    elif order.status == OrderStatus.PAID.value:
        rows.append(
            [
                InlineKeyboardButton(text="📎 Файл", callback_data=f"admin:file:{order.id}"),
                InlineKeyboardButton(text="🖨 Начать печать", callback_data=f"admin:printing:{order.id}"),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(text="📄 Запросить PDF", callback_data=f"admin:req_pdf:{order.id}"),
                InlineKeyboardButton(text="🚫 Отклонить", callback_data=f"admin:reject:{order.id}"),
            ]
        )
        rows.append([InlineKeyboardButton(text="✅ Готово", callback_data=f"admin:ready:{order.id}")])
    elif order.status == OrderStatus.PRINTING.value:
        rows.append([InlineKeyboardButton(text="📎 Файл", callback_data=f"admin:file:{order.id}")])
        rows.append([InlineKeyboardButton(text="✅ Готово", callback_data=f"admin:ready:{order.id}")])
        rows.append([InlineKeyboardButton(text="🚫 Отклонить (возврат)", callback_data=f"admin:reject:{order.id}")])
    elif order.status == OrderStatus.READY.value:
        rows.append([InlineKeyboardButton(text="🤝 Выдан", callback_data=f"admin:completed:{order.id}")])
        rows.append(
            [
                InlineKeyboardButton(text="✉️ Написать клиенту", callback_data=f"admin:msg:{order.id}"),
                InlineKeyboardButton(text="⚠️ Не забрал", callback_data=f"admin:not_picked:{order.id}"),
            ]
        )

    rows.append([InlineKeyboardButton(text="📋 Все активные заказы", callback_data="admin:orders")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
