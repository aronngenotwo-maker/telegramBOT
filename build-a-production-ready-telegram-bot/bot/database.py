from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from bot.config import PLANS, settings
from bot.models import Base, Order, PaymentStatus, User, utc_now


engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_from_telegram(self, telegram_user_id: int, username: str | None, first_name: str | None) -> User:
        user = await self.get_by_telegram_id(telegram_user_id)
        if user is None:
            user = User(telegram_user_id=telegram_user_id, username=username, first_name=first_name)
            self.session.add(user)
            await self.session.flush()
            return user
        user.username = username
        user.first_name = first_name
        return user

    async def get_by_telegram_id(self, telegram_user_id: int) -> User | None:
        result = await self.session.execute(select(User).where(User.telegram_user_id == telegram_user_id))
        return result.scalar_one_or_none()

    async def list_telegram_ids(self) -> list[int]:
        result = await self.session.execute(select(User.telegram_user_id))
        return list(result.scalars().all())

    async def expire_finished_subscriptions(self) -> int:
        stmt = (
            update(User)
            .where(User.subscription_end.is_not(None), User.subscription_end <= utc_now())
            .values(payment_status=PaymentStatus.expired)
        )
        result = await self.session.execute(stmt)
        return int(result.rowcount or 0)


class OrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_order(self, user: User, plan_key: str, order_id: str, expected_amount_sats: int, wallet_address: str, expires_at: datetime) -> Order:
        plan = PLANS[plan_key]
        user.selected_plan = plan_key
        user.payment_status = PaymentStatus.pending
        order = Order(order_id=order_id, user_id=user.id, plan_key=plan_key, price_usd=plan.price_usd, expected_amount_sats=expected_amount_sats, wallet_address=wallet_address, expires_at=expires_at)
        self.session.add(order)
        await self.session.flush()
        return order

    async def get_by_order_id(self, order_id: str) -> Order | None:
        result = await self.session.execute(select(Order).where(Order.order_id == order_id))
        return result.scalar_one_or_none()

    async def set_message_id(self, order: Order, message_id: int) -> None:
        order.telegram_message_id = message_id

    async def mark_paid(self, order: Order, tx_id: str) -> bool:
        if order.payment_status == PaymentStatus.paid or order.transaction_id:
            return False
        result = await self.session.execute(select(Order.id).where(Order.transaction_id == tx_id))
        if result.scalar_one_or_none() is not None:
            return False
        plan = PLANS[order.plan_key]
        now = utc_now()
        order.payment_status = PaymentStatus.paid
        order.transaction_id = tx_id
        order.paid_at = now
        order.user.payment_status = PaymentStatus.paid
        order.user.selected_plan = order.plan_key
        order.user.subscription_start = now
        order.user.subscription_end = now + timedelta(days=plan.duration_days)
        order.user.transaction_id = tx_id
        return True

    async def expire_order(self, order: Order) -> bool:
        if order.payment_status != PaymentStatus.pending:
            return False
        order.payment_status = PaymentStatus.expired
        order.user.payment_status = PaymentStatus.expired
        return True

    async def cancel_order(self, order: Order) -> bool:
        if order.payment_status != PaymentStatus.pending:
            return False
        order.payment_status = PaymentStatus.cancelled
        order.user.payment_status = PaymentStatus.cancelled
        return True

    async def pending_expired_orders(self) -> list[Order]:
        result = await self.session.execute(select(Order).where(Order.payment_status == PaymentStatus.pending, Order.expires_at <= utc_now()))
        return list(result.scalars().all())


class StatsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def dashboard(self) -> dict[str, int]:
        now = utc_now()
        total_users = await self._count(select(func.count(User.id)))
        active = await self._count(select(func.count(User.id)).where(User.subscription_end.is_not(None), User.subscription_end > now))
        expired = await self._count(select(func.count(User.id)).where(User.subscription_end.is_not(None), User.subscription_end <= now))
        pending = await self._count(select(func.count(Order.id)).where(Order.payment_status == PaymentStatus.pending))
        revenue = await self._count(select(func.coalesce(func.sum(Order.price_usd), 0)).where(Order.payment_status == PaymentStatus.paid))
        return {"total_users": total_users, "active_subscriptions": active, "expired_subscriptions": expired, "pending_payments": pending, "revenue": revenue}

    async def _count(self, stmt: Select[tuple[int]]) -> int:
        result = await self.session.execute(stmt)
        return int(result.scalar_one())
