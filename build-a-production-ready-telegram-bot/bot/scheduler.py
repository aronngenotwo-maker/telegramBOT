from __future__ import annotations

import logging

from telegram.ext import Application, ContextTypes

from bot.config import settings
from bot.database import OrderRepository, UserRepository, session_scope


logger = logging.getLogger(__name__)


async def check_expired_subscriptions(context: ContextTypes.DEFAULT_TYPE) -> None:
    async with session_scope() as session:
        count = await UserRepository(session).expire_finished_subscriptions()
    if count:
        logger.info("Marked %s subscriptions as expired", count)


async def check_expired_orders(context: ContextTypes.DEFAULT_TYPE) -> None:
    async with session_scope() as session:
        repo = OrderRepository(session)
        orders = await repo.pending_expired_orders()
        chat_ids = []
        for order in orders:
            if await repo.expire_order(order):
                chat_ids.append(order.user.telegram_user_id)
    for chat_id in chat_ids:
        try:
            await context.bot.send_message(chat_id, "❌ This payment request has expired.\n\nPlease create a new one.")
        except Exception:
            logger.warning("Failed to notify expired order to chat_id=%s", chat_id, exc_info=True)


def setup_jobs(application: Application) -> None:
    application.job_queue.run_repeating(check_expired_subscriptions, interval=settings.subscription_check_interval_seconds, first=60, name="subscription-expiry")
    application.job_queue.run_repeating(check_expired_orders, interval=60, first=60, name="order-expiry-sweep")
