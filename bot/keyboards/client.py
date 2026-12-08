from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.db.models import Order, OrderStatus

BTN_PRINT = "🖨 Печать"
BTN_SCAN = "📄 Скан"
BTN_PETITION = "📝 Ходатайство"
BTN_MY_ORDERS = "📦 Мои заказы"
BTN_PROFILE = "👤 Профиль"
BTN_HELP = "❓ Помощь"


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_PRINT), KeyboardButton(text=BTN_SCAN), KeyboardButton(text=BTN_PETITION)],
            [KeyboardButton(text=BTN_MY_ORDERS), KeyboardButton(text=BTN_PROFILE), KeyboardButton(text=BTN_HELP)],
        ],
        resize_keyboard=True,
    )


def consent_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Согласен", callback_data="reg:consent_yes")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel")],
        ]
    )


def step_nav_keyboard(back_cb: str | None = None) -> InlineKeyboardMarkup:
    row: list[InlineKeyboardButton] = []
    if back_cb:
        row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb))
    row.append(InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel"))
    return InlineKeyboardMarkup(inline_keyboard=[row])


def gender_keyboard(back_cb: str = "reg:back_room") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="👨 Мужской", callback_data="reg:gender:male"),
                InlineKeyboardButton(text="👩 Женский", callback_data="reg:gender:female"),
            ],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb),
                InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel"),
            ],
        ]
    )


def registration_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Всё верно", callback_data="reg:confirm")],
            [
                InlineKeyboardButton(text="✏️ ФИО", callback_data="reg:edit:full_name"),
                InlineKeyboardButton(text="✏️ Группа", callback_data="reg:edit:group_code"),
            ],
            [
                InlineKeyboardButton(text="✏️ Комната", callback_data="reg:edit:room"),
                InlineKeyboardButton(text="✏️ Пол", callback_data="reg:edit:gender"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel")],
        ]
    )


def print_mode_keyboard(now_price_rub: int, deferred_price_rub: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"⚡ Сейчас ({now_price_rub} ₽/стр.)",
                    callback_data="print:mode:now",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"🕒 Отложенно ({deferred_price_rub} ₽/стр.)",
                    callback_data="print:mode:deferred",
                )
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel")],
        ]
    )


def draft_order_keyboard(order: Order) -> InlineKeyboardMarkup:
    duplex_label = "📄 Односторонняя" if order.duplex else "📑 Двусторонняя"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=duplex_label, callback_data=f"order:toggle_duplex:{order.id}"),
                InlineKeyboardButton(text=f"🔢 Копии: {order.copies}", callback_data=f"order:copies_menu:{order.id}"),
            ],
            [
                InlineKeyboardButton(text="➖", callback_data=f"order:copies_step:{order.id}:-1"),
                InlineKeyboardButton(text=f"{order.copies} шт.", callback_data=f"order:copies_menu:{order.id}"),
                InlineKeyboardButton(text="➕", callback_data=f"order:copies_step:{order.id}:1"),
            ],
            [InlineKeyboardButton(text="💳 Оплатить", callback_data=f"order:pay:{order.id}")],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data=f"order:back_file:{order.id}"),
                InlineKeyboardButton(text="❌ Отмена", callback_data=f"order:cancel:{order.id}"),
            ],
        ]
    )


def sbp_payment_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"order:paid_confirm:{order_id}")],
            [InlineKeyboardButton(text="🧾 Приложить чек", callback_data=f"order:attach_receipt:{order_id}")],
            [InlineKeyboardButton(text="❌ Отменить заказ", callback_data=f"order:cancel:{order_id}")],
        ]
    )


def my_orders_list_keyboard(orders: list[Order]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for order in orders:
        status_icon = {
            OrderStatus.AWAITING_PRICE.value: "⏳",
            OrderStatus.AWAITING_PAYMENT.value: "💳",
            OrderStatus.PAYMENT_REVIEW.value: "🔎",
            OrderStatus.PAID.value: "✅",
            OrderStatus.PRINTING.value: "🖨",
            OrderStatus.READY.value: "🎉",
            OrderStatus.COMPLETED.value: "✔️",
            OrderStatus.CANCELLED.value: "🚫",
            OrderStatus.REJECTED.value: "↩️",
            OrderStatus.NOT_PICKED_UP.value: "⚠️",
        }.get(order.status, "•")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{status_icon} Заказ №{order.id}",
                    callback_data=f"myorder:view:{order.id}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def client_order_detail_keyboard(order: Order) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if order.status == OrderStatus.AWAITING_PAYMENT.value:
        rows.append([InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"order:paid_confirm:{order.id}")])
        rows.append([InlineKeyboardButton(text="🧾 Приложить чек", callback_data=f"order:attach_receipt:{order.id}")])
        rows.append([InlineKeyboardButton(text="❌ Отменить заказ", callback_data=f"order:cancel:{order.id}")])
    elif order.status in {OrderStatus.AWAITING_PRICE.value, OrderStatus.PAYMENT_REVIEW.value, OrderStatus.PAID.value}:
        rows.append([InlineKeyboardButton(text="❌ Отменить заказ", callback_data=f"order:cancel:{order.id}")])
    elif order.status in {OrderStatus.PRINTING.value, OrderStatus.READY.value, OrderStatus.COMPLETED.value}:
        rows.append([InlineKeyboardButton(text="⚠️ Проблема с заказом", callback_data=f"order:problem:{order.id}")])

    rows.append([InlineKeyboardButton(text="⬅️ К списку заказов", callback_data="myorder:list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def profile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✏️ ФИО", callback_data="profile:edit:full_name"),
                InlineKeyboardButton(text="✏️ Группа", callback_data="profile:edit:group_code"),
            ],
            [
                InlineKeyboardButton(text="✏️ Комната", callback_data="profile:edit:room"),
                InlineKeyboardButton(text="✏️ Пол", callback_data="profile:edit:gender"),
            ],
            [InlineKeyboardButton(text="🗑 Удалить мои файлы", callback_data="profile:delete_files")],
        ]
    )


def delete_me_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚠️ Да, удалить мой аккаунт", callback_data="profile:delete_me_confirm")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel")],
        ]
    )
