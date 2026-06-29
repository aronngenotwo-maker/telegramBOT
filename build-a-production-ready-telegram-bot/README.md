# Telegram Subscription Bot

Production-ready async Telegram bot built with python-telegram-bot v22+, SQLAlchemy ORM, SQLite by default, dynamic Bitcoin QR codes, admin stats, broadcasts, and scheduled subscription expiry checks.

## Features

- Async Telegram handlers and background jobs
- /start plan selection with assets/welcome.jpg
- 7-day and 30-day subscription plans
- Dynamic Bitcoin QR code generation with qrcode
- 10-minute payment order expiry and countdown edits
- Payment service abstraction with a Blockstream API implementation
- Duplicate transaction protection
- SQLAlchemy repository layer
- Admin dashboard with /admin
- Admin broadcast with /broadcast your message
- Docker and Docker Compose deployment

## Setup

1. Create your bot with BotFather and copy the token.
2. Copy .env.example to .env.
3. Fill in these values:

    TELEGRAM_BOT_TOKEN=your-token
    BTC_WALLET_ADDRESS=your-btc-address
    ADMIN_CHAT_ID=your-telegram-user-id
    DATABASE_URL=sqlite+aiosqlite:///./data/bot.db

Do not share your real bot token publicly. If you paste it somewhere unsafe, revoke it in BotFather and generate a new one.

## Run locally

    python -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt
    python -m bot.main

On Windows PowerShell:

    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    python -m bot.main

## Run with Docker Compose

    docker compose up -d --build

Logs:

    docker compose logs -f telegram-bot

## Payment Verification Notes

The default provider is blockstream. It checks confirmed transactions sent to BTC_WALLET_ADDRESS and verifies the received satoshi amount meets the expected amount for the selected USD plan.

For production, a single static BTC address works but is not ideal for matching multiple simultaneous users. The cleanest upgrade is BTCPay Server invoice creation with one invoice/address per order. The code isolates that work in bot/payments.py so you can add it without touching Telegram handlers.

If you set BTC_USD_RATE, the bot uses that fixed rate. Otherwise it fetches BTC/USD from CoinGecko when creating an order.

## Project Structure

    bot/
      config.py      Environment configuration and plans
      database.py    Async engine, session scope, repositories
      handlers.py    Telegram commands and callbacks
      main.py        Application entrypoint
      models.py      SQLAlchemy ORM models
      payments.py    Payment provider abstraction and Blockstream checker
      scheduler.py   Background expiry checks
      utils.py       QR, formatting, order helpers
    assets/
      welcome.jpg

## Admin Commands

- /admin shows total users, active subscriptions, expired subscriptions, pending payments, and revenue.
- /broadcast message here sends a message to all registered users.
- /access shows protected content only to users with an active paid subscription.

## Security Checklist

- Keep .env out of git.
- Run behind a process manager or Docker restart policy.
- Back up data/bot.db regularly.
- Revoke and rotate your bot token if it is exposed.
- Prefer BTCPay Server for production payment reconciliation.
