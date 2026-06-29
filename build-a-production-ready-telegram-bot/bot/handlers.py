from __future__ import annotations

import logging
from datetime import timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from bot.config import BASE_DIR, PLANS, settings
from bot.database import OrderRepository, StatsRepository, UserRepository, session_scope
from bot.models import PaymentStatus, utc_now
from bot.payments import PaymentProvider
from bot.utils import build_order_id, format_countdown, format_dt, generate_wallet_qr, sats_to_btc


logger = logging.getLogger(__name__)
WELCOME_PHOTO = BASE_DIR / "assets" / "welcome.jpg"


def plan_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔥 7 Days — $10", callback_data="plan:7d")],
        [InlineKeyboardButton("💎 30 Days — $15", callback_data="plan:30d")],
    ])


def payment_keyboard(order_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ I've Paid", callback_data=f"paid:{order_id}")],
        [InlineKeyboardButton("🔄 Refresh Status", callback_data=f"refresh:{order_id}")],
        [InlineKeyboardButton("❌ Cancel", callback_data=f"cancel:{order_id}")],
    ])


def order_caption(plan_key: str, order_id: str, price_usd: int, expected_amount_sats: int, expires_at) -> str:
    plan = PLANS[plan_key]
    return (
        f"• Plan selected: {plan.label}\n"
        f"• Price: ${price_usd}\n"
        f"• BTC amount: {sats_to_btc(expected_amount_sats)}\n"
        f"• Order ID: <code>{order_id}</code>\n\n"
        f"Bitcoin wallet address:\n<code>{settings.btc_wallet_address}</code>\n\n"
        f"Countdown: <b>{format_countdown(expires_at)}</b>\n"
        f"Expires at: {format_dt(expires_at)}"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.effective_chat is None:
        return
    async with session_scope() as session:
        await UserRepository(session).upsert_from_telegram(
            update.effective_user.id,
            update.effective_user.username,
            update.effective_user.first_name,
        )

    caption = "🟢 Welcome!\n\nHey there.\n\nChoose one of the subscription plans below."
    try:
        with WELCOME_PHOTO.open("rb") as photo:
            await update.effective_chat.send_photo(photo=photo, caption=caption, reply_markup=plan_keyboard())
    except FileNotFoundError:
        logger.warning("Welcome photo missing at %s", WELCOME_PHOTO)
        await update.effective_chat.send_message(caption, reply_markup=plan_keyboard())


async def select_plan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.message is None or update.effective_user is None:
        return
    await query.answer()

    plan_key = (query.data or "").split(":", 1)[1]
    if plan_key not in PLANS:
        await query.message.reply_text("That plan is no longer available. Please use /start again.")
        return

    provider: PaymentProvider = context.application.bot_data["payment_provider"]
    plan = PLANS[plan_key]
    expires_at = utc_now() + timedelta(minutes=settings.order_expiration_minutes)

    try:
        expected_sats = await provider.expected_sats(plan.price_usd)
    except Exception:
        logger.exception("Failed to calculate expected BTC amount")
        await query.message.reply_text("Payment setup is temporarily unavailable. Please try again soon.")
        return

    async with session_scope() as session:
        users = UserRepository(session)
        orders = OrderRepository(session)
        user = await users.upsert_from_telegram(update.effective_user.id, update.effective_user.username, update.effective_user.first_name)
        order = await orders.create_order(user, plan_key, build_order_id(), expected_sats, settings.btc_wallet_address, expires_at)
        qr = generate_wallet_qr(settings.btc_wallet_address, expected_sats)
        sent = await query.message.reply_photo(
            photo=qr,
            caption=order_caption(plan_key, order.order_id, order.price_usd, expected_sats, expires_at),
            reply_markup=payment_keyboard(order.order_id),
            parse_mode=ParseMode.HTML,
        )
        await orders.set_message_id(order, sent.message_id)
        order_id = order.order_id

    context.job_queue.run_once(expire_order_job, when=settings.order_expiration_minutes * 60, data={"order_id": order_id}, name=f"expire:{order_id}")
    context.job_queue.run_repeating(update_countdown_job, interval=30, first=30, data={"order_id": order_id, "chat_id": query.message.chat_id}, name=f"countdown:{order_id}")


async def payment_action(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None or query.message is None:
        return
    action, order_id = query.data.split(":", 1)
    if action in {"paid", "refresh"}:
        await query.answer("Checking payment status...")
        await query.message.reply_text("Checking the blockchain now. This can take a moment if the transaction is not confirmed yet.")
        await check_and_confirm_order(order_id, context, query.message.chat_id)
    elif action == "cancel":
        await query.answer()
        async with session_scope() as session:
            repo = OrderRepository(session)
            order = await repo.get_by_order_id(order_id)
            if order is None:
                await query.message.reply_text("Order not found.")
                return
            cancelled = await repo.cancel_order(order)
        await query.message.reply_text("Payment request cancelled." if cancelled else "This order can no longer be cancelled.")


async def check_and_confirm_order(order_id: str, context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    provider: PaymentProvider = context.application.bot_data["payment_provider"]
    async with session_scope() as session:
        orders = OrderRepository(session)
        order = await orders.get_by_order_id(order_id)
        if order is None:
            await context.bot.send_message(chat_id, "Order not found.")
            return
        if order.payment_status == PaymentStatus.paid:
            await context.bot.send_message(chat_id, "This payment is already confirmed.")
            return
        if order.payment_status != PaymentStatus.pending:
            await context.bot.send_message(chat_id, "This payment request is no longer active.")
            return
        if order.expires_at <= utc_now():
            await orders.expire_order(order)
            await context.bot.send_message(chat_id, "❌ This payment request has expired.\n\nPlease create a new one.")
            return

        try:
            result = await provider.check_payment(order)
        except Exception:
            logger.exception("Payment verification failed for order %s", order_id)
            await context.bot.send_message(chat_id, "Payment verification is temporarily unavailable. Please try again shortly.")
            return

        if not result.confirmed or result.transaction_id is None:
            await context.bot.send_message(chat_id, "Payment not found yet. Please refresh again after the Bitcoin transaction is confirmed.")
            return

        activated = await orders.mark_paid(order, result.transaction_id)
        expiry = order.user.subscription_end

    if activated and expiry is not None:
        await context.bot.send_message(chat_id, f"✅ Payment confirmed!\n\nYour subscription has been activated.\n\nValid until: {format_dt(expiry)}")
    else:
        await context.bot.send_message(chat_id, "This transaction was already used or confirmed.")


async def expire_order_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    order_id = context.job.data["order_id"]
    async with session_scope() as session:
        repo = OrderRepository(session)
        order = await repo.get_by_order_id(order_id)
        if order is None:
            return
        chat_id = order.user.telegram_user_id
        expired = await repo.expire_order(order)
    if expired:
        await context.bot.send_message(chat_id, "❌ This payment request has expired.\n\nPlease create a new one.")


async def update_countdown_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    async with session_scope() as session:
        order = await OrderRepository(session).get_by_order_id(data["order_id"])
        if order is None or order.payment_status != PaymentStatus.pending or order.telegram_message_id is None:
            context.job.schedule_removal()
            return
        if order.expires_at <= utc_now():
            context.job.schedule_removal()
            return
        caption = order_caption(order.plan_key, order.order_id, order.price_usd, order.expected_amount_sats, order.expires_at)
        message_id = order.telegram_message_id
        order_id = order.order_id
    try:
        await context.bot.edit_message_caption(chat_id=data["chat_id"], message_id=message_id, caption=caption, reply_markup=payment_keyboard(order_id), parse_mode=ParseMode.HTML)
    except Exception:
        logger.debug("Countdown edit skipped for order %s", data["order_id"], exc_info=True)


def is_admin(user_id: int | None) -> bool:
    return user_id == settings.admin_chat_id


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Unauthorized.")
        return
    async with session_scope() as session:
        stats = await StatsRepository(session).dashboard()
    await update.effective_message.reply_text(
        "Admin dashboard\n\n"
        f"Total users: {stats['total_users']}\n"
        f"Active subscriptions: {stats['active_subscriptions']}\n"
        f"Expired subscriptions: {stats['expired_subscriptions']}\n"
        f"Pending payments: {stats['pending_payments']}\n"
        f"Revenue: ${stats['revenue']}"
    )


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Unauthorized.")
        return
    message = " ".join(context.args or [])
    if not message:
        await update.effective_message.reply_text("Usage: /broadcast your message here")
        return
    async with session_scope() as session:
        chat_ids = await UserRepository(session).list_telegram_ids()
    sent = 0
    for chat_id in chat_ids:
        try:
            await context.bot.send_message(chat_id, message)
            sent += 1
        except Exception:
            logger.warning("Broadcast failed for chat_id=%s", chat_id, exc_info=True)
    await update.effective_message.reply_text(f"Broadcast sent to {sent}/{len(chat_ids)} users.")


async def access(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.effective_message is None:
        return
    async with session_scope() as session:
        user = await UserRepository(session).get_by_telegram_id(update.effective_user.id)
        active = bool(user and user.subscription_end and user.subscription_end > utc_now())
        expiry = user.subscription_end if user else None

    if not active:
        await update.effective_message.reply_text("Your subscription is not active yet. Use /start to choose a plan, then tap I've Paid after sending payment.")
        return

    await update.effective_message.reply_text(
        f"Access granted.\n\nValid until: {format_dt(expiry)}\n\n{settings.protected_content}"
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled Telegram update error", exc_info=context.error)
