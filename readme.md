# University Registration Bot

A Telegram bot that registers university students and gives each one a single-use invite link to the group for their faculty, year and department.

## Features

- Step-by-step registration: faculty, year, student ID, full name, phone, department
- Faculties, years and departments loaded from the database
- Blocks duplicate registrations and reused student IDs within a faculty
- `/chooseyear` to join the groups of earlier years
- Webhook mode for production, polling mode for local testing

## Tech stack

Python, aiogram 3, aiohttp, asyncpg (PostgreSQL), python-dotenv

## Setup

1. `pip install aiogram aiohttp asyncpg python-dotenv`
2. Create the tables: `faculties`, `students`, `groups`, `year_choices`
3. Add the bot as an admin with invite permission in each group
4. Create a `.env` file:

```
Telegram_BOT_TOKEN=
DATABASE_URL=
ADMIN_ID=
RUN_MODE=polling
WEBHOOK_BASE_URL=
WEBHOOK_SECRET=
PORT=8080
DB_POOL_MAX_SIZE=10
```

5. Run the main bot file with Python.
