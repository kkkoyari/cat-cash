# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

CatCash is a Telegram bot for personal and family budgeting (Russian-language UI). **`SPEC.md` is the source of truth** (written in Russian). Implementation proceeds by the stages in SPEC.md §14 (MVP = stages 1–5); a stage is done only when its acceptance criteria are met and tests pass. Stages 1 (skeleton, schema, `/start` onboarding, family spaces), 2 (Gemini parsing, expense/income records, cards, edits, `llm_retry`) 3 (FX rates, conversion, `/currency`, base-currency change in `/settings`) 4 (budget template, allocations, extra balance, alerts, `period_roll`, `/budget`) 5 (free-text questions, `/report`, `/last`, `/family`, `/export`, the remaining `/settings` items, `weekly_report`, `backup`) and 6 (income categories, splitter agent, voice messages, forecast and pace alerts, month comparison; design in SPEC.md §14.1) are implemented, and so is most of stage 8 (`specs/v2.md`: В1–В13, В15–В17, В19–В22 — balance model, savings and fund transfers, debts, card edit menu, space memory, category catalog, budget suggestion, evening reminder, balance/budget/savings questions, group onboarding with buttons, HTML "blocks" style for cards and summaries; В14 is not started, В18 is cancelled); check SPEC.md §15 for decisions already taken during implementation.

Rules from SPEC.md §0 that govern all work:
- Anything not described in SPEC.md is out of scope — do not add features. If a decision is unavoidable, pick the simplest option and record it with a date in SPEC.md §15 ("Журнал решений").
- Identifiers in code, DB and logs are English; all user-facing strings live in the `i18n/` package: `ru.py` and `en.py` with the same set of names (checked by `tests/unit/test_i18n.py`). Handlers get the right set as `t` from `ContextMiddleware` (group → space language, private chat → user language); code that writes to a space's chat uses `i18n.get(space.language)` (SPEC.md §16).
- Money is always `Decimal` / `numeric(14,2)` (rates `numeric(18,8)`), never `float`. Rounding: `ROUND_HALF_UP` to 2 places.
- Times in the DB are UTC `timestamptz` only; local time (IANA zone per space) is used only for display, relative-date parsing and month boundaries.

## Commands

Dependencies are managed with uv (`uv.lock`); run tools via `uv run` or `.venv/bin/`.

- Install: `uv sync`
- Run locally: `uv run alembic upgrade head && uv run python -m catcash` (needs `.env`, see `.env.example`)
- Server: `docker compose up -d --build` runs the bot only. It joins the external `backend_net` network and reaches a shared Postgres used by several bots. There is no bundled-Postgres compose: local runs connect to the server DB through an SSH tunnel.
- Lint/format: `uv run ruff check .` / `uv run ruff format .`
- Tests: `uv run pytest` — unit tests, integration tests against a **real Postgres**, and handler tests that feed updates to a real Dispatcher with a fake Bot (`tests/fakes.py`)
- Single test: `uv run pytest tests/unit/test_timeutil.py::test_period_bounds`
- Golden LLM tests against real Gemini (manual only, excluded by default via `addopts`): `uv run pytest -m llm`. They use the key from `.env`. The free tier has a per-minute limit, so the suite sleeps between tests and takes about 1.5 minutes.
- New migration: `uv run alembic revision --autogenerate -m "..."`, then review it (autogenerate puts the circular `users.personal_space_id` FK inline; it must stay a separate `create_foreign_key` step) and confirm with `uv run alembic check`
- Migrations must also pass `tests/integration/test_migrations_data.py`: it seeds realistic data at the first revision, upgrades one revision at a time checking that no rows are lost, checks the data at head, then downgrades and upgrades again. An empty database does not catch data bugs (an income backfill once crashed prod). If a migration touches a table or case that `SEED` does not cover, extend `SEED` and the head assertions.

Integration tests use `TEST_DATABASE_URL`, read from the environment, then `.env`, then the default `postgresql+asyncpg://localhost/catcash_test`. The current setup points `.env` at a `catcash_test` database on the server Postgres through the SSH tunnel. The session fixture drops and recreates the `public` schema (it refuses unless the database name ends in `_test`) and runs Alembic migrations. Each test then truncates all tables, and all tests share one connection pool. Over the tunnel the full suite takes a few minutes, so run single files while iterating.

Config is via `.env` (pydantic-settings); see SPEC.md §5 for variables. `DB_SCHEMA` puts all bot tables (and `alembic_version`) into one Postgres schema through the asyncpg `search_path`. ORM models stay schema-unqualified, so never hardcode `public`. The schema must already exist (SPEC.md §11). Gemini model names are changed only through `.env`.

## Team & Production Rules

Two developers work on this repository. These rules are mandatory for humans and for Claude alike.

1. **`main` is the single source of truth and must always work.** Direct pushes to `main` are forbidden; force-pushing `main` is forbidden without exception. Changes reach `main` only through a merged pull request.
2. **Every task starts from a fresh `main`:** `git checkout main && git pull origin main`, then a short-lived branch from it: `feat/...`, `fix/...`, `docs/...` or `chore/...`. One task per branch; delete the branch (remote and local) after the merge.
3. **Full cycle of a task:** branch from fresh `main` → code + tests → push the branch → pull request → check for conflicts with `main` (merge or rebase the current `main` into the branch, resolve, rerun the tests) → merge into `main` → delete the branch.
4. **Migrations:** an Alembic migration is merged only if `tests/integration/test_migrations_data.py` passes — it runs every revision on a database pre-filled with incomes and expenses, never on an empty one. If a migration touches data that `SEED` does not cover, extend `SEED` and the head assertions in the same PR.
5. **Production is deployed only from `main`, only after the merge, and only through Git.** Deploying a working branch is forbidden. Copying files to the server bypassing Git (`scp`, `rsync`, `git archive | ssh tar`) is forbidden. The server stack `/opt/stacks/catcash` is a clean clone of `main` with a read-only deploy key (`github-catcash` in `/root/.ssh/config`); nobody edits tracked files there.
6. **Deploy procedure:** `ssh <prod-host> 'cd /opt/stacks/catcash && ./scripts/deploy.sh'` (this repository is public, so the server address is not written here; ask a teammate). The script refuses to run unless the server is on a clean `main`; it then backs up the database (`/backups/predeploy-<old sha>.sql.gz`), runs `git pull --ff-only origin main`, rebuilds, tags the image `catcash-bot:<sha>`, restarts the container (migrations run on start) and checks that the container runs that image without restarts.
7. **`.env` is the only file edited on the server** (it is not in Git). Before changing it, copy it to `/root/catcash-env-backups/`; every new variable goes into `.env.example` through a PR.
8. **Rollback** goes through Git too: revert the change in a PR, merge, deploy. If a migration damaged data, restore the database from the matching `/backups/predeploy-<sha>.sql.gz` before redeploying.
9. **Claude** follows the same rules: it never pushes to `main`, never deploys from a branch or by copying files, and asks before every production deploy.

## Environments and deploy

- **Prod:** the bot runs on the server as the Dockge stack `/opt/stacks/catcash` (bot-only `docker-compose.yml` on `backend_net`, database `catcash` on the shared `postgres` container). The server `.env` is separate and is never overwritten by deploys.
- **Dev:** the local `.env` holds a separate dev bot token and points `DATABASE_URL` at `catcash_dev` on the same Postgres through the SSH tunnel (`ssh -L 5432:localhost:5432 <prod-host>`; the local Homebrew Postgres must be stopped to free port 5432). Never point the local `.env` at the prod `catcash` database: users and personal spaces are keyed by Telegram user id, so a dev bot would write into real budgets, and dev migrations would break prod.
- **Tests:** `TEST_DATABASE_URL` points at `catcash_test`, which is recreated on every run.
- **Deploy:** only via `scripts/deploy.sh` on the server, after a merge into `main` — see Team & Production Rules below.

## Architecture

Stack: Python 3.12, aiogram 3 (long polling, no webhook), SQLAlchemy 2.0 async + asyncpg + Alembic, Pydantic v2, `google-genai` with structured output, APScheduler 3.x in-process, httpx, timezonefinder. No Redis/queues/workers — memory budget is bot ≤ 300 MB, Postgres ≤ 512 MB.

Package layout is `src/catcash/` (full tree in SPEC.md §4). Strict layering:
- `bot/handlers` → `services` → `repositories`. Handlers never write SQL; services never import aiogram; `repositories/` is the only layer that writes SQL.
- Every repository function touching space data takes `space_id` explicitly and filters by it. All data access goes through `services.context.require_member(user_id, space_id)`.
- Handler modules expose `create_router()` (not a module-level router) because an aiogram Router can attach to only one Dispatcher. `bot/app.py:build_dispatcher` wires `DbSessionMiddleware` (one session/transaction per update, commit after the handler) and `ContextMiddleware` (puts `user` and `space` into handler kwargs; `space is None` means a private chat that still needs onboarding). Router order matters: membership → start (onboarding, `pending_inputs` text input) → commands.
- `bot/pipeline/` is the single message flow (new message, edited message, reply-correction, `llm_retry` job): `entry` → `parse.run_parse` → `deliver.deliver`. Cards live in `bot/cards.py`, alert sending in `bot/alerts.py`, `/budget` and question texts in `bot/replies.py`. `deliver` upserts by `(source_chat_id, source_message_id)`, so redelivery, edits and retries never duplicate records. Handler tests use `FakeLLM` (`tests/fakes.py`), whose canned answers are keyed by message text; any unknown text behaves like an LLM failure.
- `llm/` is the LLM router (`llm/router.py`, design in `specs/llm-fallback.md`): ordered `provider:model` chains from `.env` (Gemini native, Groq/Cerebras/Mistral/OpenRouter/DeepSeek via one OpenAI-compatible httpx adapter), an in-memory circuit breaker per link, repair on schema errors via `LLM_CHAIN_SMART`, Groq Whisper fallback for voice, optional shadow testing, and telemetry events written to `llm_calls` by `services/llm_telemetry.py`. Callers pass `purpose`, never a model name. The LLM never generates SQL — for questions it returns only query parameters that `services.reports.answer_query` maps onto prewritten queries. The LLM client sits behind an interface so tests can swap in a fake.

Key domain concepts (glossary in SPEC.md §2):
- **Space** = unit of isolation. Private chat → `personal` space; each group chat → its own `family` space. Spaces are fully independent; personal data must never reach a group chat.
- **Balance and leftovers are computed, never stored** — via the formulas in SPEC.md §6.1 (the source of truth): balance = Σ sign × `base_amount` over income, expenses, savings, debts and balance adjustments (`direction` in/out); allocations never change it. This is what makes backdated edits/deletes in closed months correct. `leftover_snapshot` is only for the month-end message.
- **Periods**: exactly one open `budget_period` per active space; `ensure_open_period` copies `budget_defaults` into `budget_limits`. Template/timezone/month-start-day changes apply from the next period. Backdated spend into a month with no period creates a *closed* period with empty limits.
- **Message pipeline** (SPEC.md §8.3): context middleware → reply-to-card goes to correction flow → `INSERT inbound_messages ... ON CONFLICT (chat_id, message_id) DO NOTHING` for idempotency → Gemini parse with dynamic enum of categories/members → post-validation rules (§7.4) → dispatch by intent (expense/income, allocate, question, unclear). On LLM failure the message goes to `pending` and the `llm_retry` job re-parses it.
- One message = one record; multiple records are rejected. There is no confirmation step — the bot saves immediately and shows a card with Edit/Delete buttons. Deletes are soft (`deleted_at`).
- Scheduler jobs (`fx_refresh`, `period_roll`, `weekly_report`, `llm_retry`, `backup`) keep state in the DB and must be idempotent via `job_runs`. Settings text input uses the `pending_inputs` table, not in-memory FSM.
- Currency rates: stored as USD-based rows; cross rate A→B on date d uses the latest row ≤ d for each side.

Cards, summaries, alerts and question answers are HTML (`parse_mode=formatting.HTML`, specs/v2 В15): every user string inside them goes through `formatting.esc`, and only these messages are sent with HTML — everything else stays plain text. The fake Telegram in `tests/fakes.py` rejects invalid HTML like the real API, and `sent_texts()`/`visible()` return text without tags.

Logs must not contain message text or amounts — only ids, intent, latency, statuses.

SPEC.md §7.5 holds the golden parsing examples (fixtures for unit post-processing tests and the `llm` test suite); §12 lists required test coverage per level.
