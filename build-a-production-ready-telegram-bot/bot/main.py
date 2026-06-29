from __future__ import annotations

import logging

from telegram.ext import Application, ApplicationBuilder, CallbackQueryHandler, CommandHandler

from bot.config import settings
from bot.database import init_db
from bot.handlers import access, admin, broadcast, error_handler, payment_action, select_plan, start
from bot.payments import get_payment_provider
from bot.scheduler import setup_jobs


def configure_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


async def post_init(application: Application) -> None:
    await init_db()
    application.bot_data["payment_provider"] = get_payment_provider()
    setup_jobs(application)
    logging.getLogger(__name__).info("Bot initialized")


def build_application() -> Application:
    return ApplicationBuilder().token(settings.telegram_bot_token).post_init(post_init).build()


def main() -> None:
    configure_logging()
    application = build_application()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin))
    application.add_handler(CommandHandler("broadcast", broadcast))
    application.add_handler(CommandHandler("access", access))
    application.add_handler(CallbackQueryHandler(select_plan, pattern=r"^plan:"))
    application.add_handler(CallbackQueryHandler(payment_action, pattern=r"^(paid|refresh|cancel):"))
    application.add_error_handler(error_handler)
    application.run_polling(allowed_updates=None, close_loop=False)


if __name__ == "__main__":
    main()
