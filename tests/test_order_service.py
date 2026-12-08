from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from bot.config import Settings
from bot.db.models import Base, Gender, OrderStatus, PaymentMethod, PrintMode
from bot.db.repositories import SettingsRepository, UserRepository
from bot.services.orders import OrderActionError, OrderService


@pytest.fixture
def test_config(tmp_path) -> Settings:
    return Settings(
        BOT_TOKEN="123456:TEST",
        ADMIN_ID=999999,
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        REDIS_URL="redis://localhost:6379/0",
        STORAGE_DIR=tmp_path,
        DEFAULT_PRICE_PRINT_NOW=7,
        DEFAULT_PRICE_PRINT_DEFERRED=5,
    )


@pytest_asyncio.fixture
async def session(test_config: Settings) -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db_session:
        await SettingsRepository(db_session, test_config).ensure_defaults()
        await db_session.commit()
        yield db_session
    await engine.dispose()


@pytest.mark.asyncio
async def test_sbp_payment_and_kopecks_refund_to_balance(
    session: AsyncSession, test_config: Settings
) -> None:
    user = await UserRepository(session).create(
        telegram_id=101,
        full_name="Иванов Иван Иванович",
        group_code="4376",
        room="412",
        gender=Gender.MALE.value,
    )
    service = OrderService(session, test_config)

    order = await service.create_print_draft(
        user=user,
        print_mode=PrintMode.NOW.value,
        pages=12,
        file_path="",
        original_file_name="lab.pdf",
        file_hash="abc123",
        telegram_file_id="file_1",
    )
    assert order.base_price_kopecks == 8400

    await service.initiate_payment(order, user)
    assert order.status == OrderStatus.AWAITING_PAYMENT.value
    assert order.payment_method == PaymentMethod.SBP.value
    assert 1 <= order.unique_kopecks <= 99
    assert order.payable_kopecks == 8400 + order.unique_kopecks
    assert order.expires_at is not None

    await service.submit_payment(order)
    assert order.status == OrderStatus.PAYMENT_REVIEW.value

    await service.confirm_payment(order, user)
    assert order.status == OrderStatus.PAID.value
    # Unique kopecks overpayment credited to user balance
    assert user.balance_kopecks == order.unique_kopecks


@pytest.mark.asyncio
async def test_full_balance_payment_and_cancel_rules(
    session: AsyncSession, test_config: Settings
) -> None:
    user_repo = UserRepository(session)
    user = await user_repo.create(
        telegram_id=102,
        full_name="Петрова Анна Сергеевна",
        group_code="4376",
        room="501",
        gender=Gender.FEMALE.value,
    )
    await user_repo.adjust_balance(user, 10000, "Начальный баланс")
    service = OrderService(session, test_config)

    order = await service.create_print_draft(
        user=user,
        print_mode=PrintMode.NOW.value,
        pages=10,
        file_path="",
        original_file_name="report.pdf",
        file_hash="hash_2",
        telegram_file_id="file_2",
    )
    assert order.base_price_kopecks == 7000

    await service.initiate_payment(order, user)
    assert order.status == OrderStatus.PAID.value
    assert order.payment_method == PaymentMethod.BALANCE.value
    assert user.balance_kopecks == 3000

    # Cancel before printing -> full refund to balance
    refund = await service.cancel_by_client(order, user)
    assert refund == 7000
    assert order.status == OrderStatus.CANCELLED.value
    assert user.balance_kopecks == 10000


@pytest.mark.asyncio
async def test_cannot_cancel_after_printing_starts(
    session: AsyncSession, test_config: Settings
) -> None:
    user_repo = UserRepository(session)
    user = await user_repo.create(
        telegram_id=103,
        full_name="Сидоров Олег Петрович",
        group_code="1234",
        room="210",
        gender=Gender.MALE.value,
    )
    await user_repo.adjust_balance(user, 5000, "Баланс")
    service = OrderService(session, test_config)

    order = await service.create_print_draft(
        user=user,
        print_mode=PrintMode.NOW.value,
        pages=5,
        file_path="",
        original_file_name="doc.pdf",
        file_hash="hash_3",
        telegram_file_id="file_3",
    )
    await service.initiate_payment(order, user)
    await service.start_printing(order)

    with pytest.raises(OrderActionError):
        await service.cancel_by_client(order, user)

    # Admin can still reject and refund
    refund = await service.reject_by_admin(order, user)
    assert refund == 3500
    assert order.status == OrderStatus.REJECTED.value
    assert user.balance_kopecks == 5000


@pytest.mark.asyncio
async def test_expire_unpaid_order_returns_reserved_balance(
    session: AsyncSession, test_config: Settings
) -> None:
    user_repo = UserRepository(session)
    user = await user_repo.create(
        telegram_id=104,
        full_name="Козлов Дмитрий Игоревич",
        group_code="4376",
        room="305",
        gender=Gender.MALE.value,
    )
    await user_repo.adjust_balance(user, 2000, "Баланс")
    service = OrderService(session, test_config)

    order = await service.create_print_draft(
        user=user,
        print_mode=PrintMode.NOW.value,
        pages=10,
        file_path="",
        original_file_name="slides.pdf",
        file_hash="hash_4",
        telegram_file_id="file_4",
    )
    await service.initiate_payment(order, user)
    assert order.status == OrderStatus.AWAITING_PAYMENT.value
    assert user.balance_kopecks == 0
    assert order.balance_used_kopecks == 2000

    # Attach user relation for expiration
    order.user = user
    refund = await service.expire_unpaid_order(order)
    assert refund == 2000
    assert order.status == OrderStatus.CANCELLED.value
    assert user.balance_kopecks == 2000
