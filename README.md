<p align="center">
  <img src="docs/assets/hero.jpg" alt="CatCash: your family budget, kept in a Telegram chat" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-280C5F" alt="Python 3.12">
  <img src="https://img.shields.io/badge/aiogram-3-280C5F" alt="aiogram 3">
  <img src="https://img.shields.io/badge/PostgreSQL-SQLAlchemy%202%20async-280C5F" alt="PostgreSQL with async SQLAlchemy 2">
  <img src="https://img.shields.io/badge/LLM-Gemini%20%2B%20fallbacks-7B4DFF" alt="Gemini with fallback providers">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-FB01B0" alt="MIT license"></a>
</p>

**CatCash is a Telegram bot that keeps personal and family budgets.** You write "taxi 12" or send a voice message, and an LLM turns it into a record with an amount, category, currency and date. There are no forms to fill in. Add the bot to a group chat and the whole family shares one budget.

The bot runs in production, speaks English and Russian, and fits in a 300 MB container.

<p align="center">
  <img src="docs/assets/demo.jpg" alt="Chat examples: recording an expense by text and voice, converting lari to dollars, answering a question, showing the monthly budget" width="100%">
</p>
<p align="center"><sub>Replies rendered by the bot's own formatting code, with sample data.</sub></p>

## What it does

- **Records from plain text or voice.** "groceries 34 yesterday", "+5000 salary", "50 lari khinkali". One message with several expenses becomes several records.
- **Fixes by reply.** Answer a card with "not 12, 15" or "that was a cafe" and the record is updated. Editing the original message works too.
- **Budgets that warn you.** Limits per category, alerts at 80% and 100%, and an early alert when the month is heading for overspending.
- **Answers questions.** "How much did we spend on cafes in November?"
- **Savings, debts and balance checks**, in any mix of currencies, converted at the daily rate.
- **Reports and CSV export**, a weekly summary and an optional evening reminder.
- **Private stays private.** Your private chat and each group are separate spaces, and personal records never show up in a group.

## How it works

```mermaid
flowchart LR
    U([Text or voice]) --> D{Seen before?}
    D -- yes --> X([Ignore])
    D -- no --> R[LLM router]
    R --> V[Schema check<br/>and domain rules]
    V --> S[(PostgreSQL)]
    S --> C([Card with<br/>Fix and Delete])
    R -. every model failed .-> P[Retry queue]
    P -. every 5 minutes .-> R
```

The interesting part is making an unreliable model safe to use with money:

- **The LLM never does the accounting.** It returns structured JSON, which is checked against a schema and domain rules. Balances and budgets are computed in SQL and `Decimal`, never `float`.
- **The LLM never writes SQL.** For a question it only picks parameters for queries written in advance.
- **A model can fail and the message still gets through.** The router tries a chain of providers (Gemini, Groq, Cerebras, Mistral, OpenRouter, DeepSeek), pauses the broken ones with a circuit breaker, and asks a stronger model to repair an invalid answer. If all of them fail, the message waits in a queue and is retried for about an hour.
- **Nothing is recorded twice.** Repeated Telegram updates, edits and retries all lead back to the same record.
- **The balance is computed, not stored**, so fixing an expense from last month corrects everything after it.
- **Logs contain no message text or amounts**, only ids, statuses and timings.

> **A real incident.** Gemini once stopped answering audio requests. Its timeouts used up the whole time budget, so the Whisper fallback got 0.1 seconds and voice messages were stuck for 15 minutes. Now the fallback has its own reserved time and a limited number of retries, and [tests](tests/unit/test_llm_router.py) replay that failure.

## Tech stack

| Area | Tools |
| --- | --- |
| Bot | Python 3.12, aiogram 3, APScheduler |
| Data | PostgreSQL, SQLAlchemy 2 (async), asyncpg, Alembic |
| LLM | Gemini with structured output, fallback providers over httpx, Whisper on Groq for voice, Pydantic v2 |
| Quality | pytest, Ruff, uv |
| Delivery | Docker Compose and a deploy script that backs up the database first |

**Tests.** 400+ tests run by default. Integration tests use a real PostgreSQL and send updates through the real dispatcher with a fake Telegram. Every migration also runs step by step on a database filled with data. A separate set of 99 tests checks parsing against live models.

## Project layout

```
src/catcash/
├── bot/           Telegram handlers, message pipeline, cards
├── services/      budgets, records, currencies, reports
├── repositories/  the only layer that writes SQL
├── llm/           router, providers, prompts, response checks
├── scheduler/     retries, exchange rates, summaries, backups
├── i18n/          all texts in English and Russian
└── db/            models and sessions
```

## Run it locally

You need [uv](https://docs.astral.sh/uv/), PostgreSQL, a bot token from [@BotFather](https://t.me/BotFather) and a [Gemini API key](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/kkkoyari/cat-cash.git && cd cat-cash
uv sync
createdb catcash_dev
cp .env.example .env    # set BOT_TOKEN, GEMINI_API_KEY and DATABASE_URL
uv run alembic upgrade head
uv run python -m catcash
```

To run the tests:

```bash
createdb catcash_test
uv run pytest
```

The test database is wiped on every run. Its name must end in `_test`.

## Documentation

The project is built spec-first: behaviour is described before it is coded, and decisions are logged with dates. These documents are in Russian.

- [SPEC.md](SPEC.md): the full specification and decision log
- [specs/llm-fallback.md](specs/llm-fallback.md): design of the LLM router
- [CONTRIBUTING.md](CONTRIBUTING.md): branches, pull requests, migrations and deploys

## Authors

Built by [@kkkoyari](https://github.com/kkkoyari) and [@Fful](https://github.com/Fful). Released under the [MIT license](LICENSE).
