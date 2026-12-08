from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import Settings
from bot.db.models import Order, OrderStatus, PrintMode, User
from bot.db.repositories import OrderRepository, SettingKey, SettingsRepository
from bot.keyboards.admin import admin_order_keyboard
from bot.keyboards.client import (
    BTN_PRINT,
    draft_order_keyboard,
    main_menu_keyboard,
    print_mode_keyboard,
    sbp_payment_keyboard,
    step_nav_keyboard,
)
from bot.services.files import (
    FileProcessingError,
    is_supported_print_file,
    prepare_print_pdf,
    safe_delete_file,
)
from bot.services.formatting import (
    format_admin_order_card,
    format_client_order_card,
    format_draft_card,
    format_sbp_payment_card,
)
from bot.services.orders import OrderActionError, OrderService
from bot.services.pricing import format_rub
from bot.states.states import PrintOrderStates

logger = logging.getLogger(__name__)
router = Router(name="print_order")


async def _get_owned_order(
    session: AsyncSession, order_id: int, user: User | None
) -> Order | None:
    if user is None:
        return None
    order = await OrderRepository(session).get_by_id(order_id)
    if order is None or order.user_id != user.id:
        return None
    return order


async def _notify_admin_order(
    bot: Bot,
    config: Settings,
    order: Order,
    user: User,
    *,
    receipt_file_id: str | None = None,
) -> None:
    text = format_admin_order_card(order, user)
    msg = await bot.send_message(
        config.admin_id,
        text,
        reply_markup=admin_order_keyboard(order),
    )
    order.admin_message_id = msg.message_id
    if receipt_file_id:
        try:
            await bot.send_photo(config.admin_id, receipt_file_id, caption=f"🧾 Чек к заказу №{order.id}")
        except Exception:
            try:
                await bot.send_document(config.admin_id, receipt_file_id, caption=f"🧾 Чек к заказу №{order.id}")
            except Exception:
                logger.warning("Failed to forward receipt for order %s", order.id)


@router.message(F.text == BTN_PRINT)
async def menu_print(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    await state.clear()
    if current_user is None:
        await message.answer("Сначала пройдите регистрацию командой /start.")
        return

    settings_repo = SettingsRepository(session, config)
    is_available = await settings_repo.get_bool(SettingKey.ADMIN_IS_AVAILABLE)
    now_price = await settings_repo.get_int(SettingKey.PRICE_PRINT_NOW_KOPECKS) // 100
    def_price = await settings_repo.get_int(SettingKey.PRICE_PRINT_DEFERRED_KOPECKS) // 100

    if not is_available:
        await state.set_state(PrintOrderStates.choose_mode)
        await message.answer(
            "Выберите режим печати:",
            reply_markup=print_mode_keyboard(now_price, def_price),
        )
        return

    await state.update_data(print_mode=PrintMode.NOW.value)
    await state.set_state(PrintOrderStates.upload_file)
    await message.answer(
        f"📎 Отправьте файл для печати (<b>PDF</b>, <b>DOC</b> или <b>DOCX</b>).\n"
        f"Цена: <b>{now_price} ₽</b> за страницу.",
        reply_markup=step_nav_keyboard(),
    )


@router.callback_query(PrintOrderStates.choose_mode, F.data.startswith("print:mode:"))
async def cb_choose_mode(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    config: Settings,
) -> None:
    mode = callback.data.split(":")[-1]
    if mode not in {PrintMode.NOW.value, PrintMode.DEFERRED.value}:
        await callback.answer("Некорректный режим", show_alert=True)
        return

    await state.update_data(print_mode=mode)
    await state.set_state(PrintOrderStates.upload_file)
    price = await OrderService(session, config).get_price_per_page(mode) // 100
    if callback.message:
        await callback.message.edit_text(
            f"📎 Отправьте файл для печати (<b>PDF</b>, <b>DOC</b> или <b>DOCX</b>).\n"
            f"Цена: <b>{price} ₽</b> за страницу.",
            reply_markup=step_nav_keyboard(back_cb="print:back_mode"),
        )
    await callback.answer()


@router.callback_query(F.data == "print:back_mode")
async def cb_back_mode(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    config: Settings,
) -> None:
    settings_repo = SettingsRepository(session, config)
    now_price = await settings_repo.get_int(SettingKey.PRICE_PRINT_NOW_KOPECKS) // 100
    def_price = await settings_repo.get_int(SettingKey.PRICE_PRINT_DEFERRED_KOPECKS) // 100
    await state.set_state(PrintOrderStates.choose_mode)
    if callback.message:
        await callback.message.edit_text(
            "Выберите режим печати:",
            reply_markup=print_mode_keyboard(now_price, def_price),
        )
    await callback.answer()


@router.message(PrintOrderStates.upload_file, F.document)
async def msg_upload_file(
    message: Message,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    if current_user is None or message.document is None:
        return

    doc = message.document
    filename = doc.file_name or "document"
    if not is_supported_print_file(filename):
        await message.answer(
            "❌ Поддерживаются только файлы <b>PDF, DOC и DOCX</b>. Отправьте подходящий файл.",
            reply_markup=step_nav_keyboard(),
        )
        return

    data = await state.get_data()
    print_mode = data.get("print_mode", PrintMode.NOW.value)
    order_service = OrderService(session, config)

    # Large file (> 20 MB): cannot be downloaded via standard Bot API, forward to admin
    if doc.file_size and doc.file_size > config.max_bot_file_bytes:
        order = await order_service.create_large_file_order(
            user=current_user,
            print_mode=print_mode,
            original_file_name=filename,
            telegram_file_id=doc.file_id,
        )
        await state.clear()
        await message.answer(
            f"📦 <b>Заказ №{order.id} создан!</b>\n"
            f"Файл больше {config.max_bot_file_mb} МБ — я переслал его администратору. "
            "Как только он посчитает страницы, вам придёт карточка с ценой для оплаты."
        )
        try:
            await bot.forward_message(config.admin_id, message.chat.id, message.message_id)
        except Exception:
            await bot.send_document(config.admin_id, doc.file_id, caption=f"Файл к заказу №{order.id}")
        await _notify_admin_order(bot, config, order, current_user)
        return

    status_msg = await message.answer("⏳ Обрабатываю файл и считаю страницы…")
    config.tmp_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(filename).suffix.lower()
    tmp_path = config.tmp_dir / f"dl_{uuid4().hex}{ext}"

    try:
        await bot.download(doc, destination=tmp_path)
        pdf_path, pages, file_hash = await prepare_print_pdf(
            downloaded_path=tmp_path,
            original_filename=filename,
            files_dir=config.files_dir,
            tmp_dir=config.tmp_dir,
        )
    except FileProcessingError as exc:
        safe_delete_file(tmp_path)
        await status_msg.edit_text(f"❌ {exc}", reply_markup=step_nav_keyboard())
        return
    except Exception:
        safe_delete_file(tmp_path)
        logger.exception("Unexpected error processing print file for user %s", current_user.id)
        await status_msg.edit_text(
            "❌ Не удалось обработать файл. Попробуйте отправить его в формате PDF.",
            reply_markup=step_nav_keyboard(),
        )
        return

    # Deduplication check: same file already in an active order
    existing = await OrderRepository(session).find_active_duplicate(current_user.id, file_hash)
    if existing is not None:
        safe_delete_file(pdf_path)
        await state.clear()
        if existing.status == OrderStatus.DRAFT.value:
            await status_msg.edit_text(
                "ℹ️ Этот файл уже загружен в активный заказ:\n\n"
                + format_draft_card(existing, current_user),
                reply_markup=draft_order_keyboard(existing),
            )
        else:
            await status_msg.edit_text(
                "ℹ️ Этот файл уже находится в активном заказе:\n\n"
                + format_client_order_card(existing)
            )
        return

    order = await order_service.create_print_draft(
        user=current_user,
        print_mode=print_mode,
        pages=pages,
        file_path=str(pdf_path),
        original_file_name=filename,
        file_hash=file_hash,
        telegram_file_id=doc.file_id,
    )
    await state.set_state(PrintOrderStates.configure_draft)
    await state.update_data(order_id=order.id)
    await status_msg.edit_text(
        format_draft_card(order, current_user),
        reply_markup=draft_order_keyboard(order),
    )


@router.message(PrintOrderStates.upload_file)
async def msg_upload_file_invalid(message: Message) -> None:
    await message.answer(
        "Пожалуйста, отправьте документ файлом (PDF, DOC или DOCX).",
        reply_markup=step_nav_keyboard(),
    )


@router.callback_query(F.data.startswith("order:toggle_duplex:"))
async def cb_toggle_duplex(
    callback: CallbackQuery,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or current_user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).update_draft_options(order, duplex=not order.duplex)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            format_draft_card(order, current_user),
            reply_markup=draft_order_keyboard(order),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("order:copies_step:"))
async def cb_copies_step(
    callback: CallbackQuery,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    parts = callback.data.split(":")
    order_id = int(parts[2])
    delta = int(parts[3])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or current_user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    new_copies = max(1, min(50, order.copies + delta))
    if new_copies == order.copies:
        await callback.answer("Допустимо от 1 до 50 копий")
        return

    try:
        await OrderService(session, config).update_draft_options(order, copies=new_copies)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            format_draft_card(order, current_user),
            reply_markup=draft_order_keyboard(order),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("order:copies_menu:"))
async def cb_copies_input_prompt(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or order.status != OrderStatus.DRAFT.value:
        await callback.answer("Заказ недоступен для изменения", show_alert=True)
        return
    await state.set_state(PrintOrderStates.input_copies)
    await state.update_data(order_id=order.id)
    if callback.message:
        await callback.message.edit_text(
            f"Введите нужное количество копий для заказа №{order.id} (число от 1 до 50):",
            reply_markup=step_nav_keyboard(back_cb=f"order:back_draft:{order.id}"),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("order:back_draft:"))
async def cb_back_draft(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or current_user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await state.set_state(PrintOrderStates.configure_draft)
    if callback.message:
        await callback.message.edit_text(
            format_draft_card(order, current_user),
            reply_markup=draft_order_keyboard(order),
        )
    await callback.answer()


@router.message(PrintOrderStates.input_copies)
async def msg_input_copies(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    if current_user is None:
        return
    data = await state.get_data()
    order_id = data.get("order_id")
    order = await _get_owned_order(session, int(order_id), current_user) if order_id else None
    if order is None:
        await state.clear()
        await message.answer("Заказ не найден.")
        return

    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 50):
        await message.answer(
            "❌ Введите целое число от 1 до 50.",
            reply_markup=step_nav_keyboard(back_cb=f"order:back_draft:{order.id}"),
        )
        return

    await OrderService(session, config).update_draft_options(order, copies=int(raw))
    await state.set_state(PrintOrderStates.configure_draft)
    await message.answer(
        format_draft_card(order, current_user),
        reply_markup=draft_order_keyboard(order),
    )


@router.callback_query(F.data.startswith("order:back_file:"))
async def cb_back_file(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is not None and current_user is not None and order.status == OrderStatus.DRAFT.value:
        await OrderService(session, config).cancel_by_client(order, current_user)
        mode = order.print_mode
    else:
        mode = PrintMode.NOW.value

    await state.set_state(PrintOrderStates.upload_file)
    await state.update_data(print_mode=mode)
    if callback.message:
        await callback.message.edit_text(
            "📎 Отправьте другой файл для печати (<b>PDF</b>, <b>DOC</b> или <b>DOCX</b>):",
            reply_markup=step_nav_keyboard(),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("order:pay:"))
async def cb_order_pay(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or current_user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    service = OrderService(session, config)
    try:
        await service.initiate_payment(order, current_user)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if order.status == OrderStatus.PAID.value:
        await state.clear()
        if callback.message:
            await callback.message.edit_text(
                f"✅ <b>Заказ №{order.id} полностью оплачен с баланса ({format_rub(order.balance_used_kopecks)})!</b>\n"
                "Заказ передан в работу. Когда всё будет готово, я пришлю уведомление."
            )
        await _notify_admin_order(bot, config, order, current_user)
        await callback.answer()
        return

    settings_repo = SettingsRepository(session, config)
    bank = await settings_repo.get(SettingKey.SBP_BANK)
    phone = await settings_repo.get(SettingKey.SBP_PHONE)
    recipient = await settings_repo.get(SettingKey.SBP_RECIPIENT)

    await state.set_state(PrintOrderStates.awaiting_payment)
    await state.update_data(order_id=order.id)
    if callback.message:
        await callback.message.edit_text(
            format_sbp_payment_card(
                order,
                bank=bank,
                phone=phone,
                recipient=recipient,
                timeout_minutes=config.payment_timeout_minutes,
            ),
            reply_markup=sbp_payment_keyboard(order.id),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("order:paid_confirm:"))
async def cb_order_paid_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or current_user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    try:
        await OrderService(session, config).submit_payment(order)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await state.clear()
    if callback.message:
        await callback.message.edit_text(
            f"🔎 <b>Оплата по заказу №{order.id} отправлена на проверку.</b>\n"
            "Как только администратор подтвердит перевод, придёт уведомление."
        )
    await _notify_admin_order(bot, config, order, current_user, receipt_file_id=order.receipt_file_id)
    await callback.answer()


@router.callback_query(F.data.startswith("order:attach_receipt:"))
async def cb_attach_receipt(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or order.status != OrderStatus.AWAITING_PAYMENT.value:
        await callback.answer("Заказ не ожидает оплаты", show_alert=True)
        return

    await state.set_state(PrintOrderStates.awaiting_receipt)
    await state.update_data(order_id=order.id)
    if callback.message:
        await callback.message.edit_text(
            f"🧾 Отправьте фото или PDF-файл чека по заказу №{order.id}:",
            reply_markup=step_nav_keyboard(),
        )
    await callback.answer()


@router.message(PrintOrderStates.awaiting_receipt, F.photo | F.document)
async def msg_receipt_uploaded(
    message: Message,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    if current_user is None:
        return
    data = await state.get_data()
    order_id = data.get("order_id")
    order = await _get_owned_order(session, int(order_id), current_user) if order_id else None
    if order is None:
        await state.clear()
        await message.answer("Заказ не найден.")
        return

    file_id = message.photo[-1].file_id if message.photo else message.document.file_id  # type: ignore[union-attr]
    try:
        await OrderService(session, config).submit_payment(order, receipt_file_id=file_id)
    except OrderActionError as exc:
        await state.clear()
        await message.answer(f"❌ {exc}")
        return

    await state.clear()
    await message.answer(
        f"✅ Чек получен! Оплата по заказу №{order.id} отправлена на проверку администратору.",
        reply_markup=main_menu_keyboard(),
    )
    await _notify_admin_order(bot, config, order, current_user, receipt_file_id=file_id)


@router.message(PrintOrderStates.awaiting_receipt)
async def msg_receipt_invalid(message: Message) -> None:
    await message.answer("Отправьте чек как фото или файл (PDF).", reply_markup=step_nav_keyboard())


@router.callback_query(F.data.startswith("order:cancel:"))
async def cb_order_cancel(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or current_user is None:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    was_notified_admin = order.status in {
        OrderStatus.AWAITING_PRICE.value,
        OrderStatus.PAYMENT_REVIEW.value,
        OrderStatus.PAID.value,
    }

    try:
        refund = await OrderService(session, config).cancel_by_client(order, current_user)
    except OrderActionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await state.clear()
    text = f"🚫 Заказ №{order.id} отменён."
    if refund > 0:
        text += f"\n💰 На ваш баланс возвращено: <b>{format_rub(refund)}</b>."
    if callback.message:
        await callback.message.edit_text(text)

    if was_notified_admin:
        try:
            await bot.send_message(config.admin_id, f"ℹ️ Клиент отменил заказ №{order.id}.")
        except Exception:
            pass
    await callback.answer()


@router.callback_query(F.data.startswith("order:replace_pdf:"))
async def cb_replace_pdf_start(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    current_user: User | None,
) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await _get_owned_order(session, order_id, current_user)
    if order is None or order.status != OrderStatus.PAID.value:
        await callback.answer("Заказ не найден или уже в печати", show_alert=True)
        return

    await state.set_state(PrintOrderStates.replace_with_pdf)
    await state.update_data(order_id=order.id)
    if callback.message:
        await callback.message.edit_text(
            f"📎 Отправьте PDF-файл для замены документа в заказе №{order.id}:",
            reply_markup=step_nav_keyboard(),
        )
    await callback.answer()


@router.message(PrintOrderStates.replace_with_pdf, F.document)
async def msg_replace_pdf_file(
    message: Message,
    state: FSMContext,
    bot: Bot,
    session: AsyncSession,
    config: Settings,
    current_user: User | None,
) -> None:
    if current_user is None or message.document is None:
        return
    data = await state.get_data()
    order_id = data.get("order_id")
    order = await _get_owned_order(session, int(order_id), current_user) if order_id else None
    if order is None:
        await state.clear()
        await message.answer("Заказ не найден.")
        return

    doc = message.document
    filename = doc.file_name or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        await message.answer("❌ Нужен именно PDF-файл (.pdf).", reply_markup=step_nav_keyboard())
        return

    config.tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = config.tmp_dir / f"rep_{uuid4().hex}.pdf"
    try:
        await bot.download(doc, destination=tmp_path)
        pdf_path, pages, file_hash = await prepare_print_pdf(
            downloaded_path=tmp_path,
            original_filename=filename,
            files_dir=config.files_dir,
            tmp_dir=config.tmp_dir,
        )
    except FileProcessingError as exc:
        safe_delete_file(tmp_path)
        await message.answer(f"❌ {exc}", reply_markup=step_nav_keyboard())
        return

    safe_delete_file(order.file_path)
    order.file_path = str(pdf_path)
    order.original_file_name = filename
    order.file_hash = file_hash
    order.telegram_file_id = doc.file_id
    await state.clear()

    await message.answer(
        f"✅ PDF для заказа №{order.id} обновлён ({pages} стр.) и передан администратору.",
        reply_markup=main_menu_keyboard(),
    )
    await bot.send_message(
        config.admin_id,
        f"📎 Клиент загрузил новый PDF для заказа №{order.id} ({pages} стр.).",
        reply_markup=admin_order_keyboard(order),
    )
