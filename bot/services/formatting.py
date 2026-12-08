from __future__ import annotations

import html

from bot.db.models import Gender, Order, OrderStatus, PrintMode, User
from bot.services.pricing import format_rub, format_rub_copyable

STATUS_LABELS = {
    OrderStatus.DRAFT.value: "Черновик",
    OrderStatus.AWAITING_PRICE.value: "Ожидает подсчёта страниц",
    OrderStatus.AWAITING_PAYMENT.value: "Ожидает оплаты",
    OrderStatus.PAYMENT_REVIEW.value: "Проверка оплаты",
    OrderStatus.PAID.value: "Оплачен",
    OrderStatus.PRINTING.value: "В печати",
    OrderStatus.READY.value: "Готов к выдаче",
    OrderStatus.COMPLETED.value: "Выдан",
    OrderStatus.CANCELLED.value: "Отменён",
    OrderStatus.REJECTED.value: "Отклонён (возврат на баланс)",
    OrderStatus.NOT_PICKED_UP.value: "Не забрал",
}

MODE_LABELS = {
    PrintMode.NOW.value: "Сейчас",
    PrintMode.DEFERRED.value: "Отложенно",
}

GENDER_LABELS = {
    Gender.MALE.value: "Мужской",
    Gender.FEMALE.value: "Женский",
}


def format_draft_card(order: Order, user: User) -> str:
    sides = "двусторонняя" if order.duplex else "односторонняя"
    mode = MODE_LABELS.get(order.print_mode, order.print_mode)
    filename = html.escape(order.original_file_name or "документ")
    lines = [
        f"🖨 <b>Заказ №{order.id}</b> ({mode})",
        f"📎 Файл: <code>{filename}</code>",
        "",
        f"<b>{order.pages} стр. · {order.copies} копия(и) · {sides} · {format_rub(order.base_price_kopecks)}</b>",
    ]
    if user.balance_kopecks > 0:
        lines.append(f"💰 Ваш баланс: {format_rub(user.balance_kopecks)} (спишется автоматически)")
    return "\n".join(lines)


def format_sbp_payment_card(
    order: Order,
    *,
    bank: str,
    phone: str,
    recipient: str,
    timeout_minutes: int,
) -> str:
    amount_copy = format_rub_copyable(order.payable_kopecks)
    lines = [
        f"💳 <b>Оплата заказа №{order.id} по СБП</b>",
        "",
        f"Сумма к переводу (нажмите, чтобы скопировать): <code>{amount_copy}</code> ₽",
        f"Телефон: <code>{html.escape(phone)}</code>",
        f"Банк: {html.escape(bank)}",
        f"Получатель: {html.escape(recipient)}",
        f"Комментарий к переводу: <code>{order.id}</code>",
    ]
    if order.balance_used_kopecks > 0:
        lines.append(f"\nС баланса списано: {format_rub(order.balance_used_kopecks)}")
    lines.append(
        f"\n⏱ На оплату {timeout_minutes} минут. Копейки нужны для определения вашего перевода (переплата вернётся на баланс)."
    )
    lines.append("После перевода нажмите <b>«Я оплатил»</b> (можно приложить чек).")
    return "\n".join(lines)


def format_client_order_card(order: Order) -> str:
    status = STATUS_LABELS.get(order.status, order.status)
    sides = "двусторонняя" if order.duplex else "односторонняя"
    mode = MODE_LABELS.get(order.print_mode, order.print_mode)
    pages_str = f"{order.pages} стр." if order.pages else "уточняется"
    lines = [
        f"📦 <b>Заказ №{order.id}</b>",
        f"Статус: <b>{status}</b>",
        f"Режим: {mode}",
        f"Параметры: {pages_str} · {order.copies} коп. · {sides}",
    ]
    if order.base_price_kopecks > 0:
        lines.append(f"Стоимость: {format_rub(order.base_price_kopecks)}")
    if order.status == OrderStatus.AWAITING_PAYMENT.value and order.payable_kopecks > 0:
        lines.append(f"К оплате по СБП: <code>{format_rub_copyable(order.payable_kopecks)}</code> ₽")
    return "\n".join(lines)


def format_admin_order_card(order: Order, user: User | None) -> str:
    status = STATUS_LABELS.get(order.status, order.status)
    sides = "двусторонняя" if order.duplex else "односторонняя"
    mode = MODE_LABELS.get(order.print_mode, order.print_mode)
    pages_str = f"{order.pages} стр." if order.pages else "не указано (>20 МБ)"
    user_info = (
        f"{html.escape(user.full_name)}\nГруппа: {html.escape(user.group_code)} · Комната: {html.escape(user.room)}"
        if user
        else "Клиент удалён"
    )
    lines = [
        f"🆕 <b>Заказ №{order.id}</b> · <b>{status}</b>",
        f"👤 {user_info}",
        f"🖨 {pages_str} × {order.copies} · {sides} · {mode}",
    ]
    if order.original_file_name:
        lines.append(f"📎 Файл: <code>{html.escape(order.original_file_name)}</code>")
    if order.base_price_kopecks > 0:
        lines.append(f"💵 Стоимость: {format_rub(order.base_price_kopecks)}")
    if order.balance_used_kopecks > 0:
        lines.append(f"💰 С баланса: {format_rub(order.balance_used_kopecks)}")
    if order.payable_kopecks > 0:
        lines.append(f"🏦 К переводу СБП: <b>{format_rub(order.payable_kopecks)}</b>")
    return "\n".join(lines)
