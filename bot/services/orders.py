from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import Settings
from bot.db.models import (
    Order,
    OrderStatus,
    OrderType,
    PaymentMethod,
    PrintMode,
    User,
    utcnow,
)
from bot.db.repositories import OrderRepository, SettingsRepository, SettingKey, UserRepository
from bot.services.files import safe_delete_file
from bot.services.pricing import allocate_unique_kopecks, calculate_print_price_kopecks


class OrderActionError(Exception):
    pass


class OrderService:
    def __init__(self, session: AsyncSession, config: Settings) -> None:
        self.session = session
        self.config = config
        self.orders = OrderRepository(session)
        self.users = UserRepository(session)
        self.settings = SettingsRepository(session, config)

    async def get_price_per_page(self, print_mode: str) -> int:
        if print_mode == PrintMode.DEFERRED.value:
            return await self.settings.get_int(SettingKey.PRICE_PRINT_DEFERRED_KOPECKS)
        return await self.settings.get_int(SettingKey.PRICE_PRINT_NOW_KOPECKS)

    async def create_print_draft(
        self,
        user: User,
        print_mode: str,
        pages: int,
        file_path: str,
        original_file_name: str,
        file_hash: str,
        telegram_file_id: str,
    ) -> Order:
        price_per_page = await self.get_price_per_page(print_mode)
        base_price = calculate_print_price_kopecks(pages, 1, price_per_page, duplex=False)
        order = Order(
            user_id=user.id,
            order_type=OrderType.PRINT.value,
            status=OrderStatus.DRAFT.value,
            print_mode=print_mode,
            pages=pages,
            copies=1,
            duplex=False,
            file_path=file_path,
            original_file_name=original_file_name,
            file_hash=file_hash,
            telegram_file_id=telegram_file_id,
            is_large_file=False,
            base_price_kopecks=base_price,
        )
        self.session.add(order)
        await self.session.flush()
        return order

    async def create_large_file_order(
        self,
        user: User,
        print_mode: str,
        original_file_name: str,
        telegram_file_id: str,
    ) -> Order:
        order = Order(
            user_id=user.id,
            order_type=OrderType.PRINT.value,
            status=OrderStatus.AWAITING_PRICE.value,
            print_mode=print_mode,
            pages=None,
            copies=1,
            duplex=False,
            original_file_name=original_file_name,
            telegram_file_id=telegram_file_id,
            is_large_file=True,
            base_price_kopecks=0,
        )
        self.session.add(order)
        await self.session.flush()
        return order

    async def set_large_file_pages(self, order: Order, pages: int) -> Order:
        if order.status != OrderStatus.AWAITING_PRICE.value:
            raise OrderActionError("Этот заказ не ожидает указания числа страниц.")
        if pages <= 0 or pages > 5000:
            raise OrderActionError("Число страниц должно быть от 1 до 5000.")
        price_per_page = await self.get_price_per_page(order.print_mode)
        order.pages = pages
        order.base_price_kopecks = calculate_print_price_kopecks(
            pages, order.copies, price_per_page, duplex=order.duplex
        )
        order.status = OrderStatus.DRAFT.value
        await self.session.flush()
        return order

    async def update_draft_options(
        self,
        order: Order,
        *,
        duplex: bool | None = None,
        copies: int | None = None,
    ) -> Order:
        if order.status != OrderStatus.DRAFT.value:
            raise OrderActionError("Нельзя изменить параметры после перехода к оплате.")
        if order.pages is None:
            raise OrderActionError("Количество страниц ещё не определено.")
        if duplex is not None:
            order.duplex = duplex
        if copies is not None:
            if copies < 1 or copies > 50:
                raise OrderActionError("Количество копий должно быть от 1 до 50.")
            order.copies = copies
        price_per_page = await self.get_price_per_page(order.print_mode)
        order.base_price_kopecks = calculate_print_price_kopecks(
            order.pages, order.copies, price_per_page, duplex=order.duplex
        )
        await self.session.flush()
        return order

    async def initiate_payment(self, order: Order, user: User) -> Order:
        if order.status != OrderStatus.DRAFT.value:
            raise OrderActionError("Этот заказ уже переведён на оплату или завершён.")
        if order.base_price_kopecks <= 0:
            raise OrderActionError("Некорректная стоимость заказа.")

        balance_used = min(user.balance_kopecks, order.base_price_kopecks)
        if balance_used > 0:
            await self.users.adjust_balance(
                user,
                -balance_used,
                f"Оплата заказа №{order.id} с баланса",
                order_id=order.id,
            )

        remaining = order.base_price_kopecks - balance_used
        order.balance_used_kopecks = balance_used

        if remaining == 0:
            order.payable_kopecks = 0
            order.unique_kopecks = 0
            order.payment_method = PaymentMethod.BALANCE.value
            order.status = OrderStatus.PAID.value
            order.paid_at = utcnow()
            order.expires_at = None
        else:
            active_amounts = await self.orders.list_active_payable_amounts()
            unique_kop = allocate_unique_kopecks(remaining, active_amounts)
            order.unique_kopecks = unique_kop
            order.payable_kopecks = remaining + unique_kop
            order.payment_method = PaymentMethod.SBP.value
            order.status = OrderStatus.AWAITING_PAYMENT.value
            order.expires_at = utcnow() + timedelta(minutes=self.config.payment_timeout_minutes)

        await self.session.flush()
        return order

    async def submit_payment(self, order: Order, receipt_file_id: str | None = None) -> Order:
        if order.status != OrderStatus.AWAITING_PAYMENT.value:
            raise OrderActionError("Заказ не ожидает подтверждения оплаты.")
        if receipt_file_id:
            order.receipt_file_id = receipt_file_id
        order.status = OrderStatus.PAYMENT_REVIEW.value
        order.expires_at = None
        await self.session.flush()
        return order

    async def confirm_payment(self, order: Order, user: User | None) -> Order:
        if order.status != OrderStatus.PAYMENT_REVIEW.value:
            raise OrderActionError("Оплата по этому заказу не находится на проверке.")
        order.status = OrderStatus.PAID.value
        order.paid_at = utcnow()
        # Return unique kopecks overpayment to client's balance
        if user is not None and order.unique_kopecks > 0:
            await self.users.adjust_balance(
                user,
                order.unique_kopecks,
                f"Переплата (копейки СБП) по заказу №{order.id}",
                order_id=order.id,
            )
        await self.session.flush()
        return order

    async def deny_payment(self, order: Order) -> Order:
        if order.status != OrderStatus.PAYMENT_REVIEW.value:
            raise OrderActionError("Оплата по этому заказу не находится на проверке.")
        order.status = OrderStatus.AWAITING_PAYMENT.value
        order.expires_at = utcnow() + timedelta(minutes=self.config.payment_timeout_minutes)
        await self.session.flush()
        return order

    async def start_printing(self, order: Order) -> Order:
        if order.status != OrderStatus.PAID.value:
            raise OrderActionError("Заказ должен быть в статусе «Оплачен».")
        order.status = OrderStatus.PRINTING.value
        await self.session.flush()
        return order

    async def mark_ready(self, order: Order) -> Order:
        if order.status not in {OrderStatus.PAID.value, OrderStatus.PRINTING.value}:
            raise OrderActionError("Заказ должен быть оплачен или в печати.")
        order.status = OrderStatus.READY.value
        await self.session.flush()
        return order

    async def mark_completed(self, order: Order) -> Order:
        if order.status != OrderStatus.READY.value:
            raise OrderActionError("Заказ должен быть в статусе «Готов».")
        order.status = OrderStatus.COMPLETED.value
        order.completed_at = utcnow()
        await self.session.flush()
        return order

    async def mark_not_picked_up(self, order: Order) -> Order:
        if order.status != OrderStatus.READY.value:
            raise OrderActionError("Заказ должен быть в статусе «Готов».")
        order.status = OrderStatus.NOT_PICKED_UP.value
        await self.session.flush()
        return order

    async def cancel_by_client(self, order: Order, user: User) -> int:
        """
        Cancels order by client. Returns refunded kopecks added to balance.
        Allowed before printing starts (DRAFT, AWAITING_PRICE, AWAITING_PAYMENT, PAID).
        """
        if order.status == OrderStatus.PRINTING.value:
            raise OrderActionError("Печать уже началась — отменить заказ нельзя.")
        if order.status not in {
            OrderStatus.DRAFT.value,
            OrderStatus.AWAITING_PRICE.value,
            OrderStatus.AWAITING_PAYMENT.value,
            OrderStatus.PAYMENT_REVIEW.value,
            OrderStatus.PAID.value,
        }:
            raise OrderActionError("Этот заказ уже нельзя отменить.")

        refund_kopecks = 0
        if order.status == OrderStatus.PAID.value:
            refund_kopecks = order.base_price_kopecks
        elif order.balance_used_kopecks > 0:
            refund_kopecks = order.balance_used_kopecks

        if refund_kopecks > 0:
            await self.users.adjust_balance(
                user,
                refund_kopecks,
                f"Возврат за отмену заказа №{order.id}",
                order_id=order.id,
            )

        safe_delete_file(order.file_path)
        order.file_path = None
        order.status = OrderStatus.CANCELLED.value
        order.expires_at = None
        await self.session.flush()
        return refund_kopecks

    async def reject_by_admin(self, order: Order, user: User | None) -> int:
        if order.status not in {
            OrderStatus.AWAITING_PRICE.value,
            OrderStatus.AWAITING_PAYMENT.value,
            OrderStatus.PAYMENT_REVIEW.value,
            OrderStatus.PAID.value,
            OrderStatus.PRINTING.value,
        }:
            raise OrderActionError("Этот заказ уже нельзя отклонить.")

        refund_kopecks = 0
        if order.status in {OrderStatus.PAID.value, OrderStatus.PRINTING.value}:
            refund_kopecks = order.base_price_kopecks
        elif order.balance_used_kopecks > 0:
            refund_kopecks = order.balance_used_kopecks

        if user is not None and refund_kopecks > 0:
            await self.users.adjust_balance(
                user,
                refund_kopecks,
                f"Возврат за отклонение заказа №{order.id}",
                order_id=order.id,
            )

        safe_delete_file(order.file_path)
        order.file_path = None
        order.status = OrderStatus.REJECTED.value
        order.expires_at = None
        await self.session.flush()
        return refund_kopecks

    async def expire_unpaid_order(self, order: Order) -> int:
        if order.status != OrderStatus.AWAITING_PAYMENT.value:
            return 0
        refund_kopecks = 0
        if order.user is not None and order.balance_used_kopecks > 0:
            refund_kopecks = order.balance_used_kopecks
            await self.users.adjust_balance(
                order.user,
                refund_kopecks,
                f"Возврат резерва (истёк срок оплаты заказа №{order.id})",
                order_id=order.id,
            )
        safe_delete_file(order.file_path)
        order.file_path = None
        order.status = OrderStatus.CANCELLED.value
        order.expires_at = None
        await self.session.flush()
        return refund_kopecks
