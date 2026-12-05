# CatCash — техническое задание на реализацию (v1.0)

Дата: 2026-10-21. Статус: утверждено. Продуктовое описание и история решений — Claude Doc «CatCash — ТЗ (v1.0)». При расхождении правит этот файл.

## 0. Как работать с этим документом

- Документ написан для разработчиков и агентов, реализующих бота. Всё, что здесь не описано, — вне рамок. Новых функций не добавлять; если без решения не обойтись, выбрать самый простой вариант и записать его в раздел 15 «Журнал решений реализации».
- Реализация идёт по этапам (раздел 14). Этап считается готовым, когда выполнены его критерии приёмки и проходят тесты.
- Идентификаторы в коде, БД и логах — на английском. Тексты для пользователя — на русском и английском, собраны в пакете `i18n/` (`ru.py`, `en.py` с одинаковым набором имён; раздел 16).
- Деньги — только `Decimal` и `numeric`, никогда `float`.
- Время в БД — только UTC (`timestamptz`). Местное время нужно только для показа, разбора относительных дат и границ месяца.

## 1. Продукт в двух абзацах

CatCash — Telegram-бот для учёта денег. В личке с ботом человек ведёт личный бюджет. В групповом чате, куда добавлен бот, участники ведут общий семейный бюджет. Любое сообщение в этих чатах — про деньги: расход, доход, добавка к категории из экстра-баланса или вопрос. Бот разбирает текст через Gemini API, сразу сохраняет запись и показывает карточку с кнопками «Исправить» и «Удалить». Подтверждения нет.

У каждого спейса (личного или семейного) есть базовая валюта, шаблон бюджета по категориям, бюджет текущего месяца и экстра-баланс. Экстра-баланс — накопительная копилка, куда идут доходы и остатки месяцев. Из неё можно добавить денег в категорию на текущий месяц. Спейсы полностью независимы, переводов между ними нет.

## 2. Глоссарий

| Термин | Значение |
| --- | --- |
| Space (спейс) | Контейнер данных и единица изоляции. Тип `personal` или `family`. |
| Personal space | Создаётся при `/start` в личке. Единственный участник — владелец. Видит только владелец. |
| Family space | Создаётся, когда бота добавили в групповой чат. Один групповой чат = один спейс. Участники — все, кто пишет в чат. |
| Transaction | Расход (`EXPENSE`, с категорией) или доход (`INCOME`, без категории). |
| Category | Категория расходов, свой справочник у каждого спейса. Подкатегорий нет. |
| Budget template | Лимиты по категориям из `/settings`. Из него создаётся бюджет каждого нового месяца. |
| Budget period | Бюджетный месяц спейса: `[period_start, period_end)` в UTC, вычисленный по местному поясу и дню начала месяца. |
| Limit | Лимит категории в конкретном периоде (копия шаблона на момент открытия периода). |
| Allocation (добавка) | «+2000 еда»: перенос суммы из экстра-баланса в лимит категории текущего периода. |
| Extra balance | Экстра-баланс спейса: доходы + остатки закрытых периодов − добавки. Вычисляется, не хранится. |
| Base currency | Базовая валюта спейса. В ней считаются бюджеты, балансы и отчёты. |
| Card | Ответ бота на запись: текст + inline-кнопки. |

## 3. Стек и ограничения

| Компонент | Выбор |
| --- | --- |
| Язык | Python 3.12 |
| Бот | aiogram 3.x, long polling (webhook не используем: нет HTTPS-прокси) |
| БД | PostgreSQL 16 (`postgres:16-alpine`) |
| ORM / драйвер / миграции | SQLAlchemy 2.0 async + asyncpg + Alembic |
| Валидация и настройки | Pydantic v2, pydantic-settings |
| LLM | Gemini API, официальный SDK `google-genai`, structured output (JSON Schema) |
| Планировщик | APScheduler 3.x, `AsyncIOScheduler(timezone="UTC")`, в процессе бота |
| HTTP-клиент | httpx (курсы валют) |
| Часовой пояс по геопозиции | `timezonefinder` (офлайн) |
| Тесты | pytest, pytest-asyncio; интеграционные — на реальном Postgres |
| Линтер / формат | ruff |
| Упаковка | Dockerfile + docker-compose.yml, запуск через Dockge |

Ограничения сервера: 4 ГБ RAM общие с другими сервисами. Бюджет памяти: бот ≤ 300 МБ, Postgres ≤ 512 МБ (`mem_limit` в compose). Redis, очереди, отдельные воркеры и локальные модели не используем. Цель масштаба: до ~20 пользователей без изменений архитектуры.

## 4. Структура репозитория

```
catcash/
  pyproject.toml
  Dockerfile
  docker-compose.yml
  .env.example
  alembic.ini
  migrations/                 # Alembic
  src/catcash/
    __main__.py               # точка входа: python -m catcash
    config.py                 # Settings (pydantic-settings)
    logging.py                # JSON-логи в stdout
    i18n/                     # тексты: ru.py, en.py — одинаковые имена (16)
    db/
      base.py                 # DeclarativeBase, naming convention
      models.py               # все ORM-модели (раздел 5)
      session.py              # engine, async_sessionmaker, pool_size=5
    repositories/             # единственный слой, который пишет SQL
      users.py spaces.py categories.py transactions.py
      budgets.py rates.py inbound.py jobs.py
    services/                 # бизнес-логика, без aiogram
      context.py              # резолв пользователя, спейса, членства
      records.py              # создание/правка/удаление расходов, доходов, добавок
      budgets.py              # периоды, лимиты, экстра-баланс, закрытие месяца
      alerts.py
      currency.py             # конвертация, курсы, форматирование денег
      reports.py              # отчёты и ответы на вопросы
      timeutil.py             # пояса, границы периодов, разбор дат
      topics.py               # рабочий топик группы с топиками: ссылки, General (14.2)
      export.py               # CSV
    llm/
      client.py               # обёртка над google-genai: таймаут, ретрай, семафор
      schemas.py              # Pydantic-модели ответа (раздел 7)
      prompts.py              # шаблоны промптов
      parser.py               # parse_message(), parse_correction()
    bot/
      app.py                  # Bot, Dispatcher, роутеры, middlewares, запуск polling
      middlewares.py          # DB-сессия, контекст пользователя/спейса
      callback_data.py        # фабрики CallbackData
      keyboards.py
      menu.py                 # меню команд «/», уборка старой нижней клавиатуры (16)
      formatting.py           # карточки, отчёты
      sending.py              # отправка в чат спейса — в рабочий топик (14.2)
      handlers/
        start.py              # /start, онбординг
        membership.py         # my_chat_member, chat_member, миграция в супергруппу
        topics.py             # /set_topic, ссылка на топик, кнопка выбора топика (14.2)
        lang.py               # /lang, выбор и смена языка (16)
        commands.py           # /report /budget /last /family /export /currency /help
        settings.py           # /settings и его подменю
        messages.py           # свободный текст → запись / вопрос
        edits.py              # edited_message, reply на карточку
        callbacks.py          # кнопки карточек
    scheduler/
      setup.py                # регистрация задач
      jobs.py                 # fx_refresh, period_roll, weekly_report, llm_retry, backup
  tests/
    unit/ integration/ llm/   # llm/ — с маркером @pytest.mark.llm, ходят в реальный Gemini
```

Правила слоёв: handlers → services → repositories. Handlers не пишут SQL. Services не импортируют aiogram. Каждая функция репозитория, читающая или меняющая данные спейса, принимает `space_id` явным аргументом и фильтрует по нему.

## 5. Конфигурация (.env)

| Переменная | Пример / по умолчанию | Назначение |
| --- | --- | --- |
| `BOT_TOKEN` | — | Токен Telegram-бота |
| `DATABASE_URL` | `postgresql+asyncpg://catcash:***@db:5432/catcash` | Подключение к БД (пользователь, пароль, хост, база) |
| `DB_SCHEMA` | `public` | Схема Postgres бота; задаётся через `search_path` соединения. На сервере — своя схема у каждого бота |
| `GEMINI_API_KEY` | — | Ключ Google AI Studio |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Модель разбора записей |
| `GEMINI_MODEL_QUESTIONS` | `gemini-3.1-flash-lite` | Модель для вопросов свободным текстом |
| `GEMINI_MODEL_FALLBACK` | `gemini-3.5-flash` | Модель для повторной попытки, если основная не ответила; пусто — та же |
| `RATE_LIMIT_MESSAGES` | `10` | Защита от спама: сколько сообщений на разбор от одного человека за окно; 0 — без лимита |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Окно лимита |
| `LLM_TIMEOUT_SECONDS` | `15` | Таймаут одного вызова |
| `LLM_MAX_CONCURRENCY` | `4` | Семафор одновременных вызовов |
| `LLM_RETRY_MAX_ATTEMPTS` | `12` | Сколько раз доразбирать сообщение в статусе `pending` |
| `FX_API_URL` | `https://open.er-api.com/v6/latest/USD` | Источник курсов (раздел 9) |
| `DEFAULT_CURRENCY` | `RUB` | Валюта по умолчанию при онбординге |
| `DEFAULT_TIMEZONE` | `Europe/Moscow` | Пояс, если угадать не удалось |
| `BACKUP_DIR` | `/backups` | Куда класть дампы |
| `BACKUP_KEEP_DAYS` | `14` | Сколько дней хранить дампы |
| `LOG_LEVEL` | `INFO` | Уровень логов |

Названия моделей Gemini проверить по актуальной странице цен перед запуском; модель меняется только через `.env`.

## 6. Модель данных (PostgreSQL)

Ниже — целевая схема. Реализуется ORM-моделями и миграциями Alembic. Все `id` — `bigint generated always as identity`, все времена — `timestamptz` (UTC), деньги — `numeric(14,2)`, курсы — `numeric(18,8)`, валюты — `char(3)` в верхнем регистре (ISO 4217).

```sql
CREATE TABLE users (
  id                 bigint PRIMARY KEY,
  telegram_user_id   bigint NOT NULL UNIQUE,
  first_name         text NOT NULL,
  username           text,
  language_code      text,
  timezone           text NOT NULL,                 -- IANA, напр. 'Europe/Moscow'
  language           text NOT NULL DEFAULT 'ru' CHECK (language IN ('ru','en')),  -- язык бота (16)
  menu_language      text,                          -- у пользователя осталась убранная нижняя клавиатура (16); null — нет
  personal_space_id  bigint REFERENCES spaces(id),  -- null до /start
  created_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE spaces (
  id                     bigint PRIMARY KEY,
  type                   text NOT NULL CHECK (type IN ('personal','family')),
  name                   text NOT NULL,             -- название чата или «Личный»
  telegram_chat_id       bigint UNIQUE,             -- null у personal
  owner_user_id          bigint NOT NULL REFERENCES users(id),
  base_currency          char(3) NOT NULL,
  timezone               text NOT NULL,             -- IANA
  month_start_day        smallint NOT NULL DEFAULT 1 CHECK (month_start_day BETWEEN 1 AND 28),
  weekly_report_enabled  boolean NOT NULL DEFAULT true,
  status                 text NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  topic_id               bigint,                    -- группа с топиками: рабочий топик (14.2), General = 1; null — не выбран
  language               text NOT NULL DEFAULT 'ru' CHECK (language IN ('ru','en')),  -- язык чата спейса (16)
  created_at             timestamptz NOT NULL DEFAULT now(),
  CHECK ((type = 'personal') = (telegram_chat_id IS NULL))
);

CREATE TABLE space_members (
  space_id        bigint NOT NULL REFERENCES spaces(id),
  user_id         bigint NOT NULL REFERENCES users(id),
  role            text NOT NULL CHECK (role IN ('owner','member')),
  input_currency  char(3),                         -- /currency GEL: валюта ввода по умолчанию для этого участника
  joined_at       timestamptz NOT NULL DEFAULT now(),
  left_at         timestamptz,
  PRIMARY KEY (space_id, user_id)
);
CREATE INDEX ON space_members (user_id);                                   -- /family: семьи пользователя

CREATE TABLE categories (
  id           bigint PRIMARY KEY,
  space_id     bigint NOT NULL REFERENCES spaces(id),
  name         text NOT NULL,
  emoji        text NOT NULL DEFAULT '',
  sort_order   int NOT NULL DEFAULT 0,
  is_default   boolean NOT NULL DEFAULT false,      -- «Другое» — fallback-категория
  is_archived  boolean NOT NULL DEFAULT false,
  default_key  text                                  -- ключ стартовой категории (16); null — своя или переименованная
);
CREATE UNIQUE INDEX ON categories (space_id, lower(name));

-- Каждое входящее сообщение, которое бот взялся разбирать. Основа идемпотентности и доразбора.
CREATE TABLE inbound_messages (
  id               bigint PRIMARY KEY,
  space_id         bigint NOT NULL REFERENCES spaces(id),
  user_id          bigint NOT NULL REFERENCES users(id),
  chat_id          bigint NOT NULL,
  message_id       bigint NOT NULL,
  text             text NOT NULL,
  input_kind       text NOT NULL DEFAULT 'text' CHECK (input_kind IN ('text','voice')),
  message_sent_at  timestamptz NOT NULL,
  status           text NOT NULL CHECK (status IN ('pending','parsed','unclear','failed')),
  result_kind      text CHECK (result_kind IN ('transaction','allocation','question','unclear','multiple')),
  attempts         int NOT NULL DEFAULT 0,
  model            text,
  llm_response     jsonb,
  latency_ms       int,
  clarification             text,    -- переспрос бота на это сообщение (8.3)
  clarification_message_id  bigint,  -- id сообщения бота с переспросом
  answers_inbound_id        bigint REFERENCES inbound_messages(id),  -- это ответ на переспрос
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (chat_id, message_id)
);
CREATE INDEX ON inbound_messages (id) WHERE status = 'pending';            -- очередь llm_retry
CREATE INDEX ON inbound_messages (chat_id, clarification_message_id)
  WHERE clarification_message_id IS NOT NULL;                              -- reply на переспрос

CREATE TABLE transactions (
  id                  bigint PRIMARY KEY,
  space_id            bigint NOT NULL REFERENCES spaces(id),
  user_id             bigint NOT NULL REFERENCES users(id),          -- автор
  inbound_message_id  bigint REFERENCES inbound_messages(id),
  type                text NOT NULL CHECK (type IN ('EXPENSE','INCOME')),
  category_id         bigint REFERENCES categories(id),
  original_amount     numeric(14,2) NOT NULL CHECK (original_amount > 0),
  original_currency   char(3) NOT NULL,
  exchange_rate       numeric(18,8) NOT NULL CHECK (exchange_rate > 0),  -- 1 original = rate base
  base_amount         numeric(14,2) NOT NULL,
  rate_date           date NOT NULL,
  note                text,                                               -- «такси»
  raw_text            text NOT NULL,
  spent_at            timestamptz NOT NULL,
  message_sent_at     timestamptz NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  updated_by_user_id  bigint REFERENCES users(id),
  source_chat_id      bigint,
  source_message_id   bigint,
  bot_message_id      bigint,                                             -- карточка
  deleted_at          timestamptz,
  CHECK ((type = 'EXPENSE') = (category_id IS NOT NULL))
);
CREATE INDEX ON transactions (space_id, spent_at) WHERE deleted_at IS NULL;
CREATE INDEX ON transactions (space_id, category_id, spent_at) WHERE deleted_at IS NULL;
CREATE INDEX ON transactions (source_chat_id, source_message_id) WHERE deleted_at IS NULL;  -- записи сообщения
CREATE INDEX ON transactions (source_chat_id, bot_message_id) WHERE deleted_at IS NULL;     -- правка reply-ем
CREATE INDEX ON transactions (space_id, created_at, id) WHERE deleted_at IS NULL;          -- /last

CREATE TABLE budget_defaults (            -- шаблон из /settings
  space_id     bigint NOT NULL REFERENCES spaces(id),
  category_id  bigint NOT NULL REFERENCES categories(id),
  amount       numeric(14,2) NOT NULL CHECK (amount >= 0),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (space_id, category_id)
);

CREATE TABLE budget_periods (
  id                bigint PRIMARY KEY,
  space_id          bigint NOT NULL REFERENCES spaces(id),
  period_start      timestamptz NOT NULL,
  period_end        timestamptz NOT NULL,
  status            text NOT NULL CHECK (status IN ('open','closed')),
  leftover_snapshot numeric(14,2),        -- только для итогового сообщения; источник истины — формулы раздела 6.1
  closed_at         timestamptz,
  UNIQUE (space_id, period_start)
);
CREATE UNIQUE INDEX ON budget_periods (space_id) WHERE status = 'open';

CREATE TABLE budget_limits (
  budget_period_id  bigint NOT NULL REFERENCES budget_periods(id),
  category_id       bigint NOT NULL REFERENCES categories(id),
  amount            numeric(14,2) NOT NULL CHECK (amount >= 0),
  PRIMARY KEY (budget_period_id, category_id)
);

CREATE TABLE budget_allocations (       -- «+2000 еда»
  id                  bigint PRIMARY KEY,
  space_id            bigint NOT NULL REFERENCES spaces(id),
  budget_period_id    bigint NOT NULL REFERENCES budget_periods(id),
  category_id         bigint NOT NULL REFERENCES categories(id),
  user_id             bigint NOT NULL REFERENCES users(id),
  inbound_message_id  bigint REFERENCES inbound_messages(id),
  original_amount     numeric(14,2) NOT NULL CHECK (original_amount > 0),
  original_currency   char(3) NOT NULL,
  exchange_rate       numeric(18,8) NOT NULL,
  base_amount         numeric(14,2) NOT NULL,
  raw_text            text NOT NULL,
  source_chat_id      bigint,
  source_message_id   bigint,
  bot_message_id      bigint,
  created_at          timestamptz NOT NULL DEFAULT now(),
  deleted_at          timestamptz
);
CREATE INDEX ON budget_allocations (source_chat_id, source_message_id) WHERE deleted_at IS NULL;
CREATE INDEX ON budget_allocations (source_chat_id, bot_message_id) WHERE deleted_at IS NULL;
CREATE INDEX ON budget_allocations (budget_period_id) WHERE deleted_at IS NULL;  -- добавки периода (6.1)
CREATE INDEX ON budget_allocations (space_id, created_at, id) WHERE deleted_at IS NULL;

CREATE TABLE alert_rules (
  id             bigint PRIMARY KEY,
  space_id       bigint NOT NULL REFERENCES spaces(id),
  threshold_pct  smallint NOT NULL CHECK (threshold_pct BETWEEN 1 AND 200),
  UNIQUE (space_id, threshold_pct)
);                                         -- при создании спейса: 80 и 100

CREATE TABLE alert_events (                -- порог срабатывает один раз за период на категорию
  budget_period_id  bigint NOT NULL REFERENCES budget_periods(id),
  category_id       bigint NOT NULL REFERENCES categories(id),
  threshold_pct     smallint NOT NULL,
  sent_at           timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (budget_period_id, category_id, threshold_pct)
);

CREATE TABLE currency_rates (              -- общая таблица, без space_id
  base        char(3) NOT NULL,            -- всегда 'USD'
  quote       char(3) NOT NULL,
  rate        numeric(18,8) NOT NULL,      -- 1 USD = rate quote
  rate_date   date NOT NULL,
  source      text NOT NULL,
  fetched_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (base, quote, rate_date)
);

CREATE TABLE job_runs (                    -- идемпотентность задач планировщика
  job      text NOT NULL,                  -- 'weekly_report', 'period_close'
  key      text NOT NULL,                  -- напр. 'space:12:2026-10-19'
  done_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job, key)
);

CREATE TABLE pending_inputs (              -- ожидание текстового ввода в /settings (вместо FSM в памяти)
  user_id     bigint NOT NULL REFERENCES users(id),
  chat_id     bigint NOT NULL,
  kind        text NOT NULL,               -- 'budget_template', 'category_add', 'currency_custom', ...
  space_id    bigint NOT NULL REFERENCES spaces(id),
  payload     jsonb NOT NULL DEFAULT '{}',
  expires_at  timestamptz NOT NULL,        -- now() + 10 минут
  PRIMARY KEY (user_id, chat_id)
);
```

Порядок создания таблиц в миграции — с учётом взаимных ссылок `users` ↔ `spaces` (FK `users.personal_space_id` добавить отдельным шагом).

**Стартовый справочник категорий** (копируется в каждый новый спейс, по порядку): 🛒 Продукты, 🍽 Кафе и рестораны, 🏠 Дом, 🚕 Транспорт, 💊 Здоровье, 🎉 Развлечения, 📺 Подписки, 🎁 Подарки, 📦 Другое (`is_default = true`).

### 6.1. Формулы (источник истины)

Все суммы — в базовой валюте спейса (`base_amount`), учитываются только строки с `deleted_at IS NULL`.

- `limits(P)` = Σ `budget_limits.amount` периода P.
- `allocated(P)` = Σ `budget_allocations.base_amount` периода P.
- `budget(P)` = `limits(P)` + `allocated(P)`.
- `spent(P)` = Σ `transactions.base_amount` с `type = 'EXPENSE'` и `spent_at ∈ [P.period_start, P.period_end)`.
- `leftover(P)` = `budget(P)` − `spent(P)`. Может быть отрицательным (перерасход).
- `extra_balance(S)` = Σ доходов спейса за всё время + Σ `leftover(P)` по всем **закрытым** периодам − Σ `allocated(P)` по всем периодам.
- По категории: `cat_budget(P, c)` = лимит c + добавки в c; `cat_spent(P, c)` — расходы категории в периоде.

Экстра-баланс и остатки не хранятся, а считаются SQL-запросами. Поэтому правка, удаление или трата задним числом в закрытый месяц сразу дают верный баланс. Экстра-баланс может уйти в минус; бот тогда предупреждает (раздел 8.5).

Следствие: если у спейса нет шаблона (лимиты нулевые), `extra_balance` = доходы − расходы, то есть личный спейс без бюджета работает как простой учёт.

### 6.2. Периоды

- Период — местный месяц спейса: от `month_start_day` 00:00 местного времени до того же дня следующего месяца, переведённый в UTC. Функция `timeutil.period_bounds(local_date, tz, month_start_day) -> (start_utc, end_utc)`.
- У активного спейса всегда ровно один открытый период — текущий. Его создаёт `services.budgets.ensure_open_period(space)` (при создании спейса, при первой записи и задачей `period_roll`), копируя `budget_defaults` в `budget_limits`.
- Трата задним числом в месяц, для которого периода нет (до создания спейса), создаёт **закрытый** период этого месяца с пустыми лимитами. Траты старше 365 дней не принимаются (раздел 7.4).
- Изменение шаблона в `/settings` не трогает открытый период и применяется к следующему.
- Изменение `month_start_day` или `timezone` применяется со следующего периода.

## 7. Разбор сообщений через Gemini

### 7.1. Принципы

- Одно сообщение = одна запись. Если в сообщении несколько трат, модель возвращает `multiple_records = true`, и бот просит прислать их отдельными сообщениями. (Агент-делитель — вторая версия.)
- Весь разбор — через LLM. Регулярок для сумм и валют нет.
- Модель обязана вернуть JSON по схеме (structured output). Ответ дополнительно валидируется Pydantic-моделью и правилами 7.4.
- Список категорий подставляется в схему как `enum` при каждом вызове — модель не может вернуть несуществующую категорию.
- LLM никогда не генерирует SQL. Для вопросов она возвращает только параметры запроса.

### 7.2. Схема ответа

Pydantic-модель (`llm/schemas.py`), из которой строится JSON Schema для `response_schema`. `CategoryName` и `MemberName` — динамические `Literal`/`enum`, собираются из справочника спейса и списка участников.

```python
class Query(BaseModel):
    metric: Literal["sum", "list", "count"]
    type: Literal["EXPENSE", "INCOME"] | None
    category: CategoryName | None
    date_from: date | None          # местные даты, включительно
    date_to: date | None
    member: MemberName | None       # только в семейном спейсе
    text: str | None                # поиск по note / raw_text, напр. «такси»

class ParsedMessage(BaseModel):
    intent: Literal["expense", "income", "allocate", "question", "unclear"]
    amount: Decimal | None
    currency: str | None            # ISO 4217, верхний регистр; null = не указана
    category: CategoryName | None   # обязательна для expense и allocate, null для income
    note: str | None                # 1–3 слова: «такси», «хинкали», «зарплата»
    date: date | None               # местная дата, если в тексте есть указание на день
    multiple_records: bool
    query: Query | None             # только для question
    clarification: str | None       # короткий вопрос пользователю по-русски для unclear
```

Вызов: `client.aio.models.generate_content(model=..., contents=..., config={"response_mime_type": "application/json", "response_schema": <schema>, "temperature": 0})`. Точный синтаксис сверить с актуальной документацией `google-genai` (structured output); если SDK не принимает динамический Pydantic-класс, передать JSON Schema словарём.

### 7.3. Промпт

Системная инструкция (`llm/prompts.py`), подставляемые значения в фигурных скобках:

```
Ты разбираешь сообщения в чате учёта денег. Каждое сообщение — про деньги.
Сегодня {today_local} ({weekday_ru}), часовой пояс {tz}. Базовая валюта {base_currency}.
Категории расходов: {categories}.
Категории доходов: {income_categories}.
Участники: {members}.

Правила:
1. expense — трата: сумма и на что. Категорию выбери из списка; если подходящей нет — «{default_category}».
2. income — доход: сообщение начинается с «+» и после суммы нет слова, обозначающего категорию расходов
   («+50000», «+50000 зарплата», «+1000$ премия»). Категорию дохода выбери из списка категорий доходов;
   если подходящей нет — последняя в списке. Слово после суммы — note.
   Доход без «+» тоже возможен: «зарплата 50000», «вернули долг 2000».
3. allocate — «+сумма категория»: «+2000 еда», «+500 на транспорт». Категорию выбери из списка.
4. question — вопрос о тратах или доходах. Заполни query; даты периода — местные.
5. unclear — нет суммы или смысл неясен. Заполни clarification одним коротким вопросом.
6. Если в сообщении больше одной траты — multiple_records=true, остальные поля по первой.
7. currency — ISO 4217. «руб», «₽» → RUB; «$», «доллар», «бакс» → USD; «€», «евро» → EUR;
   «лари» → GEL; «драм» → AMD; «тенге» → KZT. Не указана — null.
   Если валюта названа словом, сокращением или знаком, которых нет в этом списке, всё равно верни её код ISO 4217
   («тугрик» → MNT, «юань» → CNY, «бат» → THB, «лира» → TRY, «бел. рубль» → BYN).
   Если валюта в тексте не названа совсем — null, даже если сумма похожа на базовую валюту.
8. date — только если в тексте есть указание на день: «вчера», «позавчера», «в пятницу»
   (ближайшая прошедшая), «13 октября», «13.10». Дата без года — ближайшая прошедшая.
   Нет указания — null.
9. note — 1–3 слова о сути траты в именительном падеже, без суммы и даты,
   на языке сообщения пользователя.
Сообщения могут быть на любом языке. clarification пиши строго {по-русски | по-английски (in English)}.
```

Язык переспроса — язык спейса (раздел 16); категории в промпте — на языке спейса.

Пользовательская часть — текст сообщения как есть. Для правки reply-ем (7.6) используется второй промпт.

### 7.4. Пост-обработка и валидация

После ответа модели, в `llm/parser.py`:

| Проверка | Действие |
| --- | --- |
| Ответ не парсится или не проходит схему | Считать как сбой вызова (ретрай, затем `pending`) |
| `intent ∈ {expense, income, allocate}` и `amount` пуст или ≤ 0 | → `unclear`, «Не нашёл сумму — напишите, например, «такси 1200»» |
| `amount` > 10 000 000 | → `unclear`, переспросить сумму |
| `expense` без категории | Категория «Другое» |
| `allocate` без категории | → `unclear`, «В какую категорию добавить?» |
| `currency` нет в таблице курсов | → `unclear`, «Не знаю валюту {X}» |
| `date` в будущем (местное «сегодня») | → `unclear`, переспросить дату |
| `date` старше 365 дней | → `unclear`, «Можно записывать траты не старше года» |
| `multiple_records = true` | Ничего не записывать, «Пришлите траты по одной в сообщении» |
| Текст сообщения длиннее 500 символов | Не вызывать LLM, ответить, что сообщение слишком длинное |

**Суммы выражением.** Перед вызовом модели сумма, записанная через «+», заменяется результатом: «такси 100+50» → «такси 150», «+100+50 еда» → «+150 еда». Только «+»: минус в тексте траты — это даты («2026-10-13») и диапазоны. В `inbound_messages.text` и `raw_text` остаётся исходный текст. Разбор выражения — `amounts.evaluate`, без `eval`: числа (тысячи через пробел, до двух знаков после точки или запятой), «+» и «−».

### 7.5. Эталонные примеры (тест-набор)

Контекст: сегодня 2026-10-21 (среда), пояс Europe/Moscow, базовая валюта RUB, стартовые категории. Эти примеры — обязательный набор `tests/llm/test_golden.py` (запуск с маркером `llm`) и фикстуры для unit-тестов пост-обработки.

| Ввод | intent | amount | currency | category | note | date |
| --- | --- | --- | --- | --- | --- | --- |
| такси 1200 | expense | 1200 | null | Транспорт | такси | null |
| такси 1200 вчера | expense | 1200 | null | Транспорт | такси | 2026-10-20 |
| продукты 3400 13 октября | expense | 3400 | null | Продукты | продукты | 2026-10-13 |
| пятёрочка 2400 в пятницу | expense | 2400 | null | Продукты | пятёрочка | 2026-10-16 |
| 50 лари хинкали | expense | 50 | GEL | Кафе и рестораны | хинкали | null |
| 20 долларов подписка | expense | 20 | USD | Подписки | подписка | null |
| +50000 | income | 50000 | null | null | null | null |
| +1000$ зарплата | income | 1000 | USD | null | зарплата | null |
| вернули долг 2000 | income | 2000 | null | null | возврат долга | null |
| +2000 еда | allocate | 2000 | null | Продукты | null | null |
| сколько мы потратили на такси в сентябре? | question | — | — | — | — | query: sum, EXPENSE, text «такси», 2026-09-01…2026-09-30 |
| кофе | unclear | null | — | — | — | — |
| хлеб 80, молоко 120 | (любой) | — | — | — | — | multiple_records = true |

Английский спейс (раздел 16): пояс Europe/London, базовая валюта USD, категории по-английски.

| Ввод | intent | amount | currency | category | date |
| --- | --- | --- | --- | --- | --- |
| taxi 12 | expense | 12 | null | Transport | null |
| groceries 34 yesterday | expense | 34 | null | Groceries | 2026-10-20 |
| +5000 salary | income | 5000 | null | Salary | null |
| такси 1200 | expense | 1200 | null | Transport | null |
| кофе | unclear, clarification по-английски | | | | |

### 7.6. Правка ответом на карточку

Если пользователь отвечает (reply) на карточку бота текстом («не 1200, а 1100», «это было 13 октября», «это в кафе»), вызывается `parse_correction(record, text)`. На вход — текущие значения записи (JSON), на выход — та же `ParsedMessage` с полными новыми значениями (модель переносит неизменённые поля из исходной записи). Тип записи (`expense`/`income`/`allocate`) при правке не меняется; если модель вернула другой intent — ответить, что тип менять нельзя, и предложить удалить запись.

### 7.7. Надёжность вызова

- Семафор `LLM_MAX_CONCURRENCY`, таймаут `LLM_TIMEOUT_SECONDS`, один немедленный повтор.
- Если оба вызова не удались (таймаут, 429, 5xx, невалидный JSON): `inbound_messages.status = 'pending'`, бот отвечает на сообщение «⏳ Запишу чуть позже», задача `llm_retry` повторяет. После успешного доразбора бот удаляет или редактирует сообщение «⏳…» и присылает обычную карточку ответом на исходное сообщение. После `LLM_RETRY_MAX_ATTEMPTS` — `status = 'failed'`, бот пишет «Не получилось разобрать, отправьте ещё раз».
- В `inbound_messages` сохраняются модель, ответ (`jsonb`) и `latency_ms` каждого успешного вызова.

## 8. Поведение бота

### 8.1. Контекст сообщения

Middleware для каждого апдейта:

1. Upsert пользователя по `from_user.id` (имя, username, `language_code`).
2. Определить спейс:
   - чат `private` → личный спейс пользователя. Если его нет — запустить онбординг `/start` и не обрабатывать сообщение как запись;
   - чат `group`/`supergroup` → семейный спейс по `telegram_chat_id`. Если его нет (бот добавлен до запуска) — создать (8.2);
   - спейс в статусе `archived` → игнорировать.
3. Для семейного спейса — upsert `space_members` (role `member`, `left_at = null`).
4. Положить в `data`: `user`, `space`, `session`.

Апдейты от ботов и служебные сообщения игнорируются. Команды (`/...`) обрабатываются своими хендлерами и не идут в LLM.

### 8.2. Жизненный цикл спейсов

| Событие | Действие |
| --- | --- |
| `/start` в личке, личного спейса нет | Создать личный спейс (owner = пользователь, категории, правила алертов 80/100, открытый период), затем онбординг: валюта → часовой пояс → подсказка |
| Бота добавили в группу (`my_chat_member`, статус member/administrator) | Создать семейный спейс: `name` = название чата, валюта и пояс — из личного спейса добавившего (если нет — `DEFAULT_*`), owner = добавивший. Отправить приветствие: как писать траты, `/settings` |
| Бота удалили из группы | `status = 'archived'`, данные не удаляются. Повторное добавление — `status = 'active'` |
| Группа стала супергруппой (`migrate_to_chat_id`) | Обновить `telegram_chat_id` спейса |
| Бота добавили в группу с топиками (`chat.is_forum`), топик не выбран | После приветствия — просьба выбрать рабочий топик (14.2) |
| Участник вышел (`chat_member` left/kicked, если апдейт пришёл) | `left_at = now()` |

Онбординг `/start` (на языке, определённом по `language_code`, раздел 16):
1. «Выберите валюту личного бюджета» и кнопка смены языка («🇬🇧 Switch to English» / «🇷🇺 Переключить на русский»): кнопки RUB, USD, EUR, GEL, «Другая» (ввод кода текстом через `pending_inputs`).
2. «Ваш часовой пояс — {угадан}?» Угадывание по `language_code`: `ru`→Europe/Moscow, `uk`→Europe/Kyiv, `ka`→Asia/Tbilisi, `hy`→Asia/Yerevan, `kk`→Asia/Almaty, `be`→Europe/Minsk, `en`→Europe/London, иначе `DEFAULT_TIMEZONE`. Кнопки: «✅ Да», «Выбрать из списка» (≈12 популярных поясов), reply-кнопка «📍 Отправить геопозицию» (пояс через `timezonefinder`). Пояс сохраняется в `users.timezone` и в личный спейс.
3. Подсказка с примерами записи и упоминанием `/settings` для бюджета.

### 8.3. Обработка текстового сообщения (pipeline)

1. Контекст (8.1).
2. Если сообщение — reply на карточку бота → ветка правки (7.6, 8.6).
3. `INSERT INTO inbound_messages ... ON CONFLICT (chat_id, message_id) DO NOTHING`. Если строка уже была — выйти (повторная доставка).
4. Вызов LLM (7.7) с моделью `GEMINI_MODEL`; если intent = question — повторно разобрать вопрос моделью `GEMINI_MODEL_QUESTIONS` только при невалидном `query`.
5. Пост-обработка (7.4) и диспетчеризация по intent:
   - **expense / income** → 8.4;
   - **allocate** → 8.5;
   - **question** → 8.8;
   - **unclear** / multiple → ответ-переспрос, записи нет, `result_kind` = `unclear`/`multiple`.
6. Обновить `inbound_messages` (status, result_kind, model, response, latency).

**Ответ на переспрос.** На `unclear` бот запоминает свой вопрос: `clarification` и `clarification_message_id`. Новое сообщение (текст или голосовое) считается ответом, если это:
- reply на сообщение-переспрос — от любого участника и в любое время;
- без reply — следующее сообщение того же автора в этом чате, когда его прошлое сообщение осталось с переспросом, не позже 15 минут.

У ответа `answers_inbound_id` указывает на переспрошенное сообщение. При разборе (и при правке, и при доразборе `llm_retry`) в промпт идут прежние сообщения цепочки и вопросы бота — не больше трёх шагов; модель возвращает одну итоговую запись, а если ответ сам по себе новая запись или вопрос — разбирает только его. Запись сохраняется от автора первого сообщения цепочки, карточка — reply на ответ, `raw_text` — все сообщения цепочки через « / ». Когда сообщение после правки разобралось без переспроса, вопрос забывается.

### 8.4. Расход и доход

1. Валюта: из ответа → `space_members.input_currency` автора → `spaces.base_currency`.
2. `spent_at`: если `date` есть — местный полдень этой даты в поясе спейса, в UTC; иначе `message.date` (UTC).
3. Курс: `rate_date` = местная дата `spent_at`; `exchange_rate` = курс original→base на последнюю дату ≤ `rate_date` (раздел 9). Если валюты совпадают — 1. `base_amount = round(original_amount × exchange_rate, 2, ROUND_HALF_UP)`.
4. `ensure_period_for(spent_at)` (6.2).
5. Сохранить транзакцию, ответить карточкой (reply на сообщение), записать `bot_message_id`.
6. Для расхода — проверка алертов (8.7).

Формат карточек (`bot/formatting.py`; суммы с разделителем тысяч — неразрывный пробел, копейки только если не нулевые; дата — «21 окт», для сегодняшней — «сегодня»):

```
✅ 1 200 RUB · 🚕 Транспорт · «такси» · вчера — Герман
✅ 50 GEL · 🍽 Кафе и рестораны · «хинкали» · сегодня — Герман
   ≈ 1 650 RUB
💰 Доход 50 000 RUB · «зарплата» — Герман
   Экстра-баланс: 98 000 RUB
```

Кнопки: `[✏ Исправить] [🗑 Удалить]`.

### 8.5. Добавка из экстра-баланса («+2000 еда»)

1. Валюта и курс — как в 8.4, дата всегда текущая; период — текущий открытый.
2. Сохранить `budget_allocations`.
3. Карточка:

```
➕ 2 000 RUB → 🛒 Продукты на октябрь — Герман
   Бюджет категории: 42 000 RUB · Экстра-баланс: 46 000 RUB
```

Если экстра-баланс после добавки < 0 — добавить строку «⚠ Экстра-баланс ушёл в минус». Кнопки: `[🗑 Удалить]`.

### 8.6. Кнопки и правка

CallbackData (`bot/callback_data.py`):

| Префикс | Поля | Действие |
| --- | --- | --- |
| `tx` | `action=edit`, `id` | Заменить кнопки карточки на список категорий спейса (по 2 в ряд) + «↩ Отмена» |
| `tx` | `action=cat`, `id`, `category_id` | Сменить категорию расхода, обновить карточку, проверить алерты |
| `tx` | `action=cancel`, `id` | Вернуть исходные кнопки |
| `tx` | `action=del`, `id` | Мягко удалить (`deleted_at`), карточка → «🗑 Удалено — {имя}», кнопки убрать |
| `al` | `action=del`, `id` | Мягко удалить добавку, карточка → «🗑 Добавка отменена — {имя}» |

- Для дохода кнопка «Исправить» не показывает категории, а отвечает подсказкой «Ответьте на это сообщение исправлением, например: не 50000, а 55000».
- Авторизация: нажавший должен быть активным участником спейса записи. В семейном спейсе править и удалять может любой участник. Иначе — `answer_callback_query("Это не ваш бюджет", show_alert=True)`.
- После правки карточка получает строку «✏ изменил(а) {имя}», в БД — `updated_at`, `updated_by_user_id`.
- Сумма, валюта, дата и note правятся только reply-ем на карточку (7.6). После правки пересчитываются `exchange_rate`, `base_amount`, `rate_date`, при смене даты — период.
- **Редактирование исходного сообщения** (`edited_message`): найти запись по `(source_chat_id, source_message_id)` и полностью переразобрать новый текст. Если intent тот же — обновить запись и карточку. Если изменился — удалить старую запись и создать новую по общим правилам. Если записи не было (сообщение было unclear) — обработать как новое.

### 8.7. Алерты по лимитам

После создания или правки расхода и после удаления добавки: для категории c и её периода P, если `cat_budget(P, c) > 0`, посчитать `pct = cat_spent / cat_budget × 100`. Для каждого порога из `alert_rules` (по умолчанию 80 и 100), который `pct` достиг и которого нет в `alert_events` для (P, c), — отправить в чат спейса и записать событие:

```
⚠ 🛒 Продукты: потрачено 33 600 из 42 000 RUB (80%).
Можно добавить из экстра-баланса: «+5000 продукты». Экстра-баланс: 46 000 RUB.
```

На 100%: «🔴 Лимит превышен: …». Если после правки `pct` снова ниже порога, событие не удаляется (повторно не шлём).

### 8.8. Вопросы свободным текстом

`services.reports.answer_query(space, query)` выполняет один из заранее написанных запросов: сумма / список (до 20 строк, новые сверху) / количество, с фильтрами по типу, категории, периоду (местные даты → UTC границы), участнику (только family) и тексту (`ILIKE` по `note` и `raw_text`). Нет периода → текущий бюджетный месяц.

Пример ответа: «🚕 Транспорт («такси») за сентябрь: 8 400 RUB, 7 записей.» Если ничего не найдено — «За этот период ничего не нашёл».

### 8.9. Команды

Все команды работают в личке (для личного спейса) и в группе (для семейного), кроме отмеченных.

| Команда | Поведение |
| --- | --- |
| `/start` | Только личка. Онбординг (8.2) или, если уже пройден, краткая справка |
| `/help` | Примеры записей, команды |
| `/budget` | Бюджет текущего периода (формат ниже) |
| `/report [период]` | Доходы, расходы по категориям (сумма и доля), разбивка по участникам (family), итог периода. Период: пусто = текущий бюджетный месяц, «неделя», «прошлый месяц», «сентябрь», «2026-09». Разбор периода — без LLM, простыми правилами |
| `/last` | Последние 10 записей (расходы, доходы, добавки), у каждой — кнопки правки |
| `/family` | Только личка. Отчёт `/budget` + `/report` семейного спейса, где пользователь — активный участник; если семей несколько — сначала кнопки выбора. Только чтение |
| `/export [период]` | CSV-файл: `date_local, type, category, amount, currency, base_amount, base_currency, note, author, raw_text`; разделитель `;`, UTF-8 с BOM (для Excel) |
| `/currency CODE` · `/currency off` | Валюта ввода по умолчанию для этого участника в этом спейсе (поездки) |
| `/settings` | Меню настроек (8.10) |
| `/set_topic` | Только группа с топиками. Вести учёт в топике, где написана команда (14.2) |
| `/lang` | Выбор языка кнопками: в личке — язык пользователя и личного спейса, в группе — язык группы (16) |

Формат `/budget`:

```
Бюджет октября (1–31 окт): 102 000 RUB
🛒 Продукты     42 000  41%  потрачено 31 200 (74%)
🚕 Транспорт    10 000  10%  потрачено  4 300 (43%)
🎉 Развлечения  15 000  15%  потрачено 15 900 (106%) ⚠
…
Итого потрачено: 51 400 из 102 000 RUB
Экстра-баланс: 46 000 RUB
```

Доли — от `budget(P)`. Категории без лимита, но с расходами, показываются отдельной строкой «Без лимита: …». Если шаблона нет — показать расходы по категориям и экстра-баланс и предложить `/settings`.

### 8.10. /settings

Inline-меню; текстовый ввод — через `pending_inputs` и ForceReply (живёт 10 минут). Любой активный участник спейса может менять настройки.

| Пункт | Ввод | Эффект |
| --- | --- | --- |
| Валюта | Кнопки + «Другая» | Меняет `base_currency`. Пересчитать `base_amount` всех транзакций и добавок спейса по их `rate_date` (одна транзакция БД); перед этим подтверждение «Пересчитать N записей?» |
| Часовой пояс | Как в онбординге | Со следующего периода |
| День начала месяца | Кнопки 1–28 | Со следующего периода |
| Бюджет | Текстом, построчно: «Продукты 40000» или «Продукты 100+50+200» | Заменяет `budget_defaults`; категории ищутся без учёта регистра; неизвестные строки — в ответе списком ошибок. Применяется со следующего периода. Показать итог шаблона и доли |
| Категории | Добавить / переименовать / архивировать | Архивная категория не попадает в enum LLM; «Другое» архивировать нельзя |
| Алерты | Пороги через запятую: «80, 100» | Перезаписывает `alert_rules` |
| Еженедельный отчёт | Вкл/выкл | `weekly_report_enabled` |

### 8.11. Изоляция и приватность

- Любой запрос к данным спейса проходит через `services.context.require_member(user_id, space_id)`; репозитории фильтруют по `space_id`.
- Данные личного спейса никогда не отправляются в групповой чат и не попадают в семейные отчёты.
- `/family` показывает только семейные спейсы, где пользователь — активный участник.
- Логи: без текста сообщений и сумм; только id, intent, latency, статусы. Текст хранится только в БД.
- Row Level Security в Postgres — этап 7 (вместе с Mini App).

## 9. Курсы валют

- Провайдер за интерфейсом `RateProvider.fetch_latest() -> (date, dict[str, Decimal])`. Реализация по умолчанию — `FX_API_URL` (open.er-api.com, база USD, без ключа). Перед реализацией проверить, что ответ содержит RUB, USD, EUR, GEL, AMD, KZT, и формат поля даты; при несоответствии выбрать другой бесплатный источник и записать в журнал решений.
- Хранение: строки `(USD, quote, rate, rate_date)`; `rate_date` — дата из ответа провайдера.
- Кросс-курс A→B на дату d: берём для A и для B последнюю строку с `rate_date ≤ d`; `rate = usd_B / usd_A`. Если для какой-то валюты строк нет вообще — валюта считается неподдерживаемой (7.4).
- Список поддерживаемых валют = `quote` из последней загрузки.

## 10. Планировщик (APScheduler 3.x)

`AsyncIOScheduler(timezone="UTC", job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600})`, MemoryJobStore, запуск в `on_startup` диспетчера. Расписания — в коде, состояние — в БД, каждая задача идемпотентна.

| Задача | Триггер | Что делает |
| --- | --- | --- |
| `fx_refresh` | cron 00:15 UTC + при старте, если нет курсов за сегодня (UTC) | Загружает курсы, upsert в `currency_rates`. Ошибка — лог, повтор следующим запуском |
| `period_roll` | cron каждый час в :05 | Для каждого активного спейса: если `now ≥ open_period.period_end` — закрыть период (`status='closed'`, `leftover_snapshot`, `closed_at`), открыть новый из шаблона и отправить итог (ниже). Ключ в `job_runs`: `space:{id}:{period_start}` |
| `weekly_report` | cron каждый час в :00 | Спейсам с `weekly_report_enabled`, у которых сейчас местный понедельник 10:00–10:59, — отчёт за прошедшие 7 дней + состояние бюджета. Ключ `space:{id}:{monday_date}` |
| `llm_retry` | interval 5 минут | Доразбор `inbound_messages` со статусом `pending` (7.7) |
| `backup` | cron 03:00 UTC | `pg_dump -n $DB_SCHEMA | gzip` (только схема бота) в `BACKUP_DIR/catcash-YYYYMMDD.sql.gz`, удалить файлы старше `BACKUP_KEEP_DAYS` |

Итог месяца:

```
📊 Итог октября: потрачено 96 300 из 102 000 RUB.
Остаток 5 700 RUB ушёл в экстра-баланс → 51 700 RUB.
Бюджет ноября: 100 000 RUB (по шаблону).
```

При перерасходе: «Перерасход 3 200 RUB списан с экстра-баланса → …». Сообщение уходит в чат спейса (личка или группа).

## 11. Деплой

**Dockerfile:** `python:3.12-slim`, пакет `postgresql-client` (для `pg_dump`), зависимости из `pyproject.toml`, непривилегированный пользователь. `CMD`: `alembic upgrade head && python -m catcash`.

**docker-compose.yml** — сервер (Dockge). Postgres общий для нескольких ботов и развёрнут отдельным стеком; сервиса `db` в файле нет, бот подключается к нему по внешней сети `backend_net`. `DATABASE_URL` (пользователь и пароль бота, хост — имя контейнера Postgres в `backend_net`) и `DB_SCHEMA` берутся из `.env`. Запуск: `docker compose up -d --build`. Локального compose со встроенным Postgres нет: для разработки бот подключается к серверному Postgres через SSH-туннель, тесты — к локальному Postgres (`TEST_DATABASE_URL`).

```yaml
services:
  bot:
    build: .
    restart: unless-stopped
    env_file: .env
    volumes: [backups:/backups]
    networks: [backend_net]
    mem_limit: 300m
    logging: {driver: json-file, options: {max-size: "10m", max-file: "3"}}
networks:
  backend_net:
    external: true
volumes:
  backups:
```

Подготовка общего Postgres (один раз, под администратором БД). Схема принадлежит пользователю бота, поэтому миграции Alembic работают от его имени без дополнительных грантов; `alembic_version` тоже лежит в этой схеме. Если схемы нет, `alembic upgrade` останавливается с ошибкой.

```sql
CREATE ROLE catcash LOGIN PASSWORD '…';
GRANT CONNECT ON DATABASE <база> TO catcash;
CREATE SCHEMA catcash AUTHORIZATION catcash;
```

**Настройка бота в BotFather:** выключить privacy mode (`/setprivacy` → Disable), иначе в группах бот видит только команды. Если бот был добавлен в группу до выключения — удалить и добавить заново. Задать список команд (`/setcommands`).

`allowed_updates` при polling: `message`, `edited_message`, `callback_query`, `my_chat_member`, `chat_member`.

## 12. Тестирование

| Уровень | Что покрываем |
| --- | --- |
| Unit | `timeutil` (границы периодов для разных поясов и `month_start_day`, местный полдень, «вчера» около полуночи, переход на летнее время); округление и конвертация; форматирование сумм и карточек; пост-обработка LLM (7.4) на фикстурах из 7.5; разбор периода в `/report` |
| Интеграционные (реальный Postgres) | Формулы 6.1 на сценариях: доход → добавка → траты → закрытие → перерасход → трата задним числом в закрытый месяц → удаление. Идемпотентность `inbound_messages`. Изоляция: участник одного спейса не видит и не может изменить данные другого. `period_roll` и `weekly_report` не срабатывают дважды |
| Хендлеры | aiogram Dispatcher с фейковым Bot и фейковым LLM-клиентом: сценарии 8.3–8.6, callback-авторизация |
| LLM (маркер `llm`) | Эталонный набор 7.5 против реального Gemini; запускается вручную, не в CI. Цель — 100% совпадение intent/amount/currency/category/date |

LLM-клиент — за интерфейсом; в тестах подменяется фейком с заранее заданными ответами.

## 13. Нефункциональные требования

- Ответ на запись — в пределах ~2 секунд при доступном Gemini (цель для разбора — < 1 с, замерять по `latency_ms`).
- Рестарт бота не теряет записи и задачи (состояние в БД, идемпотентность).
- Память: бот ≤ 300 МБ, БД ≤ 512 МБ в обычной работе (проверить `docker stats`).
- Повторная доставка апдейта не создаёт дублей.
- Все пользовательские ошибки — понятным текстом по-русски, без трейсбеков.

## 14. Этапы и критерии приёмки

**Этап 1. Каркас.** Репозиторий по разделу 4, конфиг, Docker/compose, Alembic со всей схемой раздела 6, middleware контекста, `/start` с онбордингом, создание семейного спейса при добавлении в группу, стартовые категории, правила алертов, открытый период.
Приёмка: `docker compose up` поднимает бот в Dockge и он подключается к общему Postgres; `/start` в личке создаёт личный спейс с выбранными валютой и поясом; добавление в группу создаёт семейный спейс и шлёт приветствие; повторный `/start` не создаёт дублей.

**Этап 2. Запись.** LLM-клиент и парсер (7), pipeline 8.3, расходы и доходы (8.4) пока только в базовой валюте, карточки, кнопки и правка (8.6), edited_message, `llm_retry`.
Приёмка: все строки 7.5 кроме валютных дают верную запись или переспрос; «Исправить» меняет категорию; «Удалить» помечает запись удалённой; reply «не 1200, а 1100» меняет сумму; повторная доставка апдейта не создаёт дубль; при выключенном ключе Gemini сообщение переходит в `pending` и доразбирается после включения.

**Этап 3. Валюты.** Курсы (9), `fx_refresh`, конвертация, `/currency`, смена базовой валюты в `/settings`.
Приёмка: «50 лари хинкали» сохраняет GEL с курсом и `base_amount` в базовой валюте; карточка показывает «≈ … RUB»; курс берётся на дату траты; неизвестная валюта даёт переспрос.

**Этап 4. Бюджет.** Шаблон в `/settings`, периоды, добавки (8.5), экстра-баланс (6.1), алерты (8.7), `period_roll` с итогом месяца, `/budget`.
Приёмка: интеграционный сценарий из раздела 12 даёт ожидаемые числа; «+2000 еда» увеличивает лимит и уменьшает экстра-баланс; алерт 80% приходит один раз; в первый день нового периода приходит итог, остаток попадает в экстра-баланс, новый период открыт по шаблону.

**Этап 5. Отчёты и вопросы.** `/report`, `/last`, `/family`, `/export`, вопросы свободным текстом (8.8), `weekly_report`, `backup`, остальные пункты `/settings`.
Приёмка: «сколько мы потратили на такси в сентябре?» возвращает сумму и число записей; `/family` в личке показывает семейный бюджет и ничего из личного не попадает в группу; CSV открывается в Excel с кириллицей; бэкап создаётся и старые удаляются.

**MVP = этапы 1–5.**

**Этап 6 (вторая часть).** Агент-делитель для нескольких записей в сообщении, голосовые сообщения (OGG/Opus в Gemini тем же запросом), алерты по темпу трат, прогноз на конец месяца, сравнение с прошлыми месяцами, категории доходов.

### 14.1. Этап 6 — решения по реализации (2026-10-22)

В строке этапа 6 нет деталей; ниже — самые простые варианты, которые реализуются.

**Категории доходов.** У категорий появляется `kind` (`expense` / `income`). Стартовые доходные: 💼 Зарплата, 💻 Подработка, ↩ Возвраты, 🏦 Проценты и кэшбэк, 💰 Прочие доходы (`is_default` среди доходных). Миграция добавляет их во все спейсы, существующие доходы получают «Прочие доходы»; категория становится обязательной у обоих типов, её `kind` совпадает с типом транзакции. В промпте два списка, в схеме — общий enum; пост-обработка проверяет, что категория подходит к intent, иначе берёт категорию по умолчанию. Карточка дохода показывает категорию, «Исправить» на доходе открывает доходные категории. Бюджет, шаблон и алерты — только по расходным. `/report` раскладывает доходы по категориям. В `/settings` → «Категории» видны обе группы, есть «➕ Категория дохода».

**Агент-делитель.** Если в сообщении несколько записей (`multiple_records`), делается второй вызов с той же моделью и схемой `{records: [...]}` (до 10 записей). Каждая запись проходит пост-обработку 7.4 отдельно; годные сохраняются, каждая со своей карточкой (reply на исходное сообщение), про негодные — одно сообщение со списком. `result_kind = 'multiple'`. Отредактированное исходное сообщение удаляет все его записи и разбирается заново; правка reply-ем касается только своей карточки.

**Голосовые.** Голосовое до 60 секунд скачивается и отправляется в Gemini тем же запросом (аудио `audio/ogg` + тот же системный промпт); в схеме ответа добавляется `transcript`. В `inbound_messages`: `input_kind = 'voice'`, `text` — расшифровка (до разбора — «🎤 голосовое»), `file_id` голосового — в новой колонке `voice_file_id` для доразбора. `raw_text` записи — расшифровка. Длиннее 60 секунд — просьба записать короче.

**Прогноз и темп трат.** Прогноз периода = потрачено / прошедшие местные дни (включая сегодня) × дни периода; показывается в `/budget` с третьего дня периода: общая строка «Прогноз на конец месяца» и пометка «📈 ~N» у категорий, где прогноз больше бюджета. Алерт по темпу: после расхода, с третьего дня, если у категории есть бюджет, потрачено меньше 80 % и прогноз больше бюджета на 10 % и более — один раз за период на категорию («📈 Продукты: при текущем темпе к концу месяца выйдет ~48 000 из 42 000 RUB»); событие хранится в `alert_events` с `threshold_pct = 0`.

**Сравнение с прошлыми месяцами.** `/report` сравнивает с предыдущим периодом той же длины (месяц — с прошлым бюджетным месяцем, неделя — с предыдущими 7 днями): строка «К прошлому месяцу: расходы +12 % (46 600 → 52 200), доходы −5 %» и изменение у каждой категории расходов.

**Этап 7a. LLM-роутер.** Резервные провайдеры (Groq, Cerebras, Mistral, OpenRouter, DeepSeek), circuit breaker, repair при ошибке схемы, телеметрия `llm_calls`, shadow-тестирование моделей. Требования, приёмка и журнал решений — в отдельном спеке `specs/llm-fallback.md`.

**Этап 7 (продукт).** Mini App (FastAPI на том же сервисном слое; нужен HTTPS — домен с сертификатом или Cloudflare Tunnel), Row Level Security, приглашения, проверка нагрузки на ~20 пользователей.

**Этап 8 (v2).** Быстрее запись и честный баланс: «Записываю…» с правкой в карточку, короткий онбординг, настройки без отложенного действия, баланс без учёта добавок, накопления, долги, расширенная правка, память спейса, каталог категорий, продуктовая аналитика. Дизайн, порядок PR и открытые вопросы — в `specs/v2.md`; каждый PR переносит свой контракт сюда.

### 14.2. Группы с топиками (2026-10-24)

В супергруппе с топиками (`chat.is_forum`) бот работает в одном рабочем топике; номер топика (`message_thread_id`) хранится в `spaces.topic_id`. General — главный топик форума — хранится как `1`: так он выглядит в ссылках. Отдельного индекса нет: `topic_id` читается из строки `spaces`, которую бот и так берёт по `telegram_chat_id`.

**Топик не выбран.** При добавлении бота в группу с топиками после приветствия бот просит выбрать топик. Пока топик не выбран, сообщения не разбираются; на сообщение в группе бот отвечает в том же топике той же просьбой с кнопкой «📌 Вести учёт в этом топике» — не чаще раза в 10 минут на группу (счётчик в памяти процесса).

**Как выбрать.** (А) Прислать в группу ссылку на топик: `t.me/c/<id>/<топик>`, `t.me/c/<id>/<топик>/<сообщение>`, `t.me/<username>/<топик>` или ссылку на сообщение с `?thread=<топик>`; ссылка должна вести в этот же чат (`-100<id>` = id чата или `username` чата), иначе — «ссылка на топик другой группы». (Б) `/set_topic` или кнопка — топик того сообщения, где они нажаты. Подтверждение бот отправляет в выбранный топик; если Telegram его не принял (топика нет или он закрыт), топик не сохраняется.

**Топик выбран.** Сообщения, правки и кнопки из остальных топиков молча игнорируются; исключение — `/set_topic` и кнопка выбора топика: ими топик и меняют (ссылкой — из текущего рабочего топика). Все сообщения бота в чат группы — ответы, карточки, алерты, итог месяца, еженедельный отчёт, приглашения `/settings` — уходят в рабочий топик; в General — без `message_thread_id` (Telegram не принимает `1`). Если Telegram отвечает, что топика нет, сообщение отправляется без топика.

**Топик сообщения.** Решает `is_topic_message`: если он не выставлен, сообщение — из General, даже когда `message_thread_id` заполнен (так бывает у ответа на сообщение в General).

**Без топиков.** В обычных группах и в личке всё как раньше. Если в группе выключили топики, по первому сообщению из неё `topic_id` сбрасывается.

## 15. Журнал решений

Утверждено владельцем продукта (2026-10-21):

1. Спейсы полностью независимы, переводов нет; доход записывается отдельно в каждый спейс.
2. Личка → личный спейс, группа → семейный спейс этого чата. Человек в нескольких группах = несколько независимых семей.
3. В семейном спейсе любой участник правит и удаляет любые записи и меняет настройки.
4. Одно сообщение = одна запись; весь разбор через Gemini API (бесплатный тариф допустим); локальных моделей нет.
5. Подтверждения записи нет; только «Исправить» и «Удалить».
6. Подкатегорий нет: категория + `note` + `raw_text`.
7. Доходы без категорий.
8. Бюджет = шаблон по категориям в `/settings` (меняется только там, действует со следующего месяца) + добавки «+N категория» из экстра-баланса на текущий месяц.
9. Экстра-баланс = доходы + остатки месяцев − добавки; накопительный; перерасход списывается с него; может уйти в минус с предупреждением.
10. Конец месяца — автоматически, без вопросов. День начала месяца настраивается, по умолчанию 1.
11. Бюджет в личном спейсе необязателен.
12. Время в БД — UTC; местный пояс (IANA) — для показа, разбора дат и границ месяца; угадывается по языку и подтверждается при `/start`.
13. APScheduler 3.x; long polling; Python 3.12, aiogram 3, async SQLAlchemy 2, PostgreSQL, Docker/Dockge.
14. Еженедельный отчёт — понедельник 10:00 местного времени.

Решения, принятые при реализации, дописываются сюда с датой.

Решения реализации:

- 2026-10-21 (этап 1). Добавлены модули вне структуры раздела 4: `repositories/pending_inputs.py` (таблица `pending_inputs`) и `services/spaces.py` (создание, архивирование, миграция спейсов; стартовые категории и пороги алертов).
- 2026-10-21 (этап 1). Модули хендлеров отдают `create_router()` вместо модульного `router`: роутер aiogram можно подключить только к одному Dispatcher, а тесты собирают новый на каждый тест.
- 2026-10-21 (этап 1). Личный спейс создаётся при `/start` с `DEFAULT_CURRENCY` и поясом, угаданным по языку; онбординг затем меняет валюту и пояс. Пока в спейсе нет записей, смена пояса пересчитывает границы открытого периода; если записи есть — валюту при онбординге не меняем (только `/settings`).
- 2026-10-21 (этап 1). «Другая» валюта в онбординге проверяется только по формату (три латинские буквы, `pending_inputs.kind = 'currency_custom'`); проверка по таблице курсов — с этапа 3.
- 2026-10-21 (этап 1). Вопрос о поясе — два сообщения: inline-кнопки «✅ Да» / «Выбрать из списка» и отдельное сообщение с reply-кнопкой геопозиции (inline и reply-клавиатуру нельзя прикрепить к одному сообщению). Геопозицию в личке бот принимает в любой момент и обновляет пояс.
- 2026-10-21 (этап 1). Семейный спейс, созданный по первому сообщению в группе (бот добавлен до запуска), получает владельцем автора сообщения и приветствие. Служебные сообщения (вход/выход участников, смена названия и т.п.) спейсов не создают; сообщения миграции в супергруппу обрабатываются в обе стороны (`migrate_to_chat_id` и `migrate_from_chat_id`), идемпотентно.
- 2026-10-21 (этап 1). `/help` реализован уже на этапе 1 (статический текст).
- 2026-10-21 (этап 1). Образ — `python:3.12-slim-trixie`: в trixie `postgresql-client` 17, его `pg_dump` совместим с сервером 16 (в bookworm клиент 15 — не совместим). Зависимости ставятся через `uv sync --frozen` по `uv.lock`.
- 2026-10-21. Compose разделён: `docker-compose.yml` (бот + встроенный Postgres, локально) и `docker-compose.prod.yml` (только бот, внешний общий Postgres в сети `backend_net`). Добавлена настройка `DB_SCHEMA`: все таблицы бота и `alembic_version` — в своей схеме через `search_path` соединения asyncpg; схему и пользователя заранее создаёт администратор БД. Бэкап (этап 5) дампит только эту схему. `pg_dump` из образа — версии 17: сервер Postgres должен быть не новее 17.
- 2026-10-21. Локальный compose со встроенным Postgres удалён; `docker-compose.yml` — только бот в сети `backend_net`. Лимит памяти Postgres из раздела 3 теперь задаётся в стеке общего Postgres, не в этом репозитории.
- 2026-10-21 (этап 2). В правило 7 промпта (7.3) добавлено «валюту не додумывай…»: без него `gemini-3.5-flash-lite` возвращал базовую валюту вместо null в 6 из 13 эталонных примеров, что на этапе 3 перебило бы `/currency`. С правкой эталонный набор 7.5 — 13/13.
- 2026-10-21 (этап 2). Новая колонка `inbound_messages.wait_message_id` (миграция `03ecd3eb9ef6`): id сообщения «⏳ Запишу чуть позже», чтобы удалить его после доразбора или заменить на «Не получилось разобрать…».
- 2026-10-21 (этап 2). Ответ модели, не прошедший Pydantic-схему, повторяется внутри того же цикла «вызов + один повтор», что и таймауты/429/5xx (7.4, первая строка таблицы).
- 2026-10-21 (этап 2). До этапа 3 валюта, отличная от базовой, даёт переспрос «Пока записываю только в {base}…» без записи. До этапа 4 «+2000 продукты» и до этапа 5 вопросы получают ответ «появится в следующем обновлении»; в `inbound_messages` — `status='parsed'`, `result_kind` = `allocation` / `question`.
- 2026-10-21 (этап 2). Экстра-баланс (6.1) считается уже на этапе 2 — он нужен в карточке дохода. Карточка дохода показывает дату, если она не сегодняшняя. Копейки в суммах — через запятую («1 200,50»).
- 2026-10-21 (этап 2). Правка reply-ем: если оба вызова LLM не удались — ответ «Не получилось разобрать исправление», без `pending` (правки не идут через `inbound_messages`). Если дата в правке совпадает с датой записи, `spent_at` не меняется (не сдвигаем на полдень).
- 2026-10-21 (этап 2). Отредактированное сообщение, в котором больше нет записи (стало unclear/вопросом), мягко удаляет прежнюю запись, её карточка превращается в «🗑 Удалено — {имя}».
- 2026-10-21 (этап 2). Трата позже конца открытого периода (period_roll ещё не закрыл месяц) сохраняется без создания периода — период откроет `period_roll` (этап 4). `llm_retry` берёт до 20 pending-сообщений за запуск, каждое в своей транзакции с `FOR UPDATE SKIP LOCKED`.
- 2026-10-22 (этап 3). Источник курсов `open.er-api.com` проверен: есть RUB, USD, EUR, GEL, AMD, KZT; дата курсов — UTC-дата `time_last_update_unix`. Коды не из трёх букв и неположительные курсы отбрасываются. Если трата раньше самой первой загрузки курсов, берётся самый ранний курс (6.1/9 описывают только случай «строк нет вообще»).
- 2026-10-22 (этап 3). Пока курсы не загружены ни разу, код валюты при онбординге и в `/settings` проверяется только по формату; трата в чужой валюте получает «Не знаю валюту X».
- 2026-10-22 (этап 3). Валюта при правке: reply на карточку без валюты сохраняет валюту записи; отредактированное исходное сообщение без валюты — валюта ввода автора (`/currency`) или базовая.
- 2026-10-22 (этап 3). `/currency` без аргумента показывает текущую валюту ввода; `/currency <базовая>` равносилен `/currency off`; `/currency выкл` — синоним `off`.
- 2026-10-22 (этап 3). `/settings` на этапе 3 — сводка (валюта, пояс, день начала месяца) и один пункт «💱 Валюта»; остальные пункты — этап 5. «Другая» в `/settings` — `pending_inputs.kind = 'settings_currency'`. Если записей нет, базовая валюта меняется без подтверждения.
- 2026-10-22 (этап 3). Смена базовой валюты пересчитывает все транзакции и добавки спейса, включая удалённые (в подтверждении — число неудалённых); для добавок дата курса — UTC-дата `created_at` (своей `rate_date` у них нет). Лимиты, шаблон бюджета и `leftover_snapshot` не конвертируются — 8.10 требует пересчитать только транзакции и добавки. Если для какой-то записи нет курса, пересчёт откатывается (SAVEPOINT) и валюта не меняется.
- 2026-10-22. Интеграционные тесты можно гонять на отдельной базе `catcash_test` на сервере через туннель: `TEST_DATABASE_URL` читается из окружения или `.env`. Схема `public` пересоздаётся только в базе с суффиксом `_test`. Один пул соединений на весь прогон (session-scoped event loop).
- 2026-10-22 (этап 4). Месяц периода в текстах («на октябрь», «Итог октября») — месяц, на который приходится середина периода; при `month_start_day` = 25 период «25 сен – 24 окт» — октябрь.
- 2026-10-22 (этап 4). `/budget` выводится без выравнивания колонками: в Telegram пропорциональный шрифт, эмодзи ломают моноширинную вёрстку. Формат строки: «🛒 Продукты: 42 000 · 41% · потрачено 31 200 (74%)», «⚠» — при расходе ≥ 100 %.
- 2026-10-22 (этап 4). Алерт: если правка перепрыгнула сразу несколько порогов (например, до 120 %), события пишутся для всех, а сообщение одно — про наибольший порог. Сумма в подсказке «+N категория» — перерасход или 10 % бюджета категории (что больше), округлённое вверх до 1 000 (до 100, если бюджет меньше 10 000); для примера из 8.7 это 5 000.
- 2026-10-22 (этап 4). Шаблон бюджета в `/settings`: строка «Название сумма», допускаются эмодзи, двоеточие или тире и пробелы в сумме («40 000»); копейки через точку или запятую. Неразобранные строки перечисляются в ответе; если не разобрано ничего, ввод ждётся снова. «очистить» удаляет шаблон.
- 2026-10-22 (этап 4). Добавку можно исправить reply-ем на её карточку (сумма, валюта, категория), тип не меняется. Отредактированное исходное сообщение переключает добавку ↔ расход по общим правилам 8.6.
- 2026-10-22 (этап 4). `period_roll` закрывает истёкший период и открывает период текущей даты: если бот простоял несколько месяцев, промежуточные периоды не создаются (траты задним числом создадут их закрытыми по 6.2). Итог месяца отправляется после коммита; ключ `job_runs` — `space:{id}:{period_start в ISO}`. Без бюджета итог короче: «потрачено N» и экстра-баланс.
- 2026-10-22 (этап 4). Расходы открытого периода не уменьшают экстра-баланс до закрытия периода — прямое следствие формулы 6.1; `/budget` показывает их в «Итого потрачено».
- 2026-10-22 (этап 4). Правило 7 промпта переформулировано: «валюту не додумывай» заставляло модель возвращать null для валют вне списка примеров («100 тугриков» записывалось в базовой валюте). Теперь: валюта, названная любым словом или знаком, — её ISO-код (примеры MNT, CNY, THB, TRY, BYN); не названа — null. Эталонный набор дополнен «100 тугриков» и «20 бел рублей подписка» — 15/15.
- 2026-10-22 (этап 4). Текстовый ввод в `/settings` (шаблон бюджета, код валюты) засчитывается только ответом на сообщение-приглашение с ForceReply: id приглашения хранится в `pending_inputs.payload.prompt_message_id`. Остальные сообщения, пока ввод ждётся, обрабатываются как обычные (раньше «+2000 продукты» в личке принималось за строку шаблона).
- 2026-10-22 (этап 5). Вопросы (8.8): без `type` считаем расходы; без дат — текущий бюджетный месяц; только `date_from` — по сегодня, только `date_to` — с начала. Невалидный `query` (нет или `date_from > date_to`) — повтор моделью `GEMINI_MODEL_QUESTIONS`; если снова невалиден — «Не понял вопрос…». `list` — до 20 строк, новые сверху, с суммой в валюте записи и строкой «…и ещё N».
- 2026-10-22 (этап 5). Периоды `/report` и `/export`: «сентябрь» и «2026-09» — бюджетный месяц с этим именем (содержащий 15-е число); месяц без года — ближайший прошедший или текущий; «неделя» — последние 7 дней, включая сегодня; «прошлый месяц» — предыдущий бюджетный месяц.
- 2026-10-22 (этап 5). `/last` — каждая запись отдельной карточкой с кнопками (до 10 сообщений, новые внизу): так работают те же кнопки, что и у исходных карточек. Правка reply-ем работает только на исходной карточке.
- 2026-10-22 (этап 5). `/family` показывает `/budget` и `/report` текущего месяца семьи; в группе отвечает «только в личке». `/export` выгружает только транзакции (добавки — внутренние переносы); `type` — «расход»/«доход», суммы с десятичной запятой (Excel с русской локалью).
- 2026-10-22 (этап 5). `/settings`: пояс — из списка (в группах кнопку геопозиции показать нельзя); смена пояса личного спейса меняет и пояс пользователя. Пояс и день начала месяца действуют со следующего периода: новый период начинается ровно с конца прежнего, первый после смены может быть короче месяца. Категории: эмодзи — символы до первой буквы; имя уникально без учёта регистра (включая архивные); при переименовании без эмодзи старое эмодзи сохраняется; восстановления из архива нет. Алерты: «нет» отключает все пороги.
- 2026-10-22 (этап 5). `weekly_report` — отчёт за прошлую неделю (пн–вс) и `/budget`. `backup` — `pg_dump --schema=DB_SCHEMA --no-owner`, пароль через `PGPASSWORD` (не в аргументах процесса), запись в `.part` с переименованием; ротация — по дате в имени файла.
- 2026-10-22. Окружения: прод-бот работает на сервере (стек Dockge `/opt/stacks/catcash`, база `catcash`); для отладки — отдельный dev-бот (свой токен) и отдельная база `catcash_dev` на том же Postgres, локальный `.env` указывает на неё. Общая база для dev и prod недопустима: пользователи и личные спейсы привязаны к Telegram id человека, а миграции dev-кода ломали бы прод. `catcash_test` — только для автотестов (пересоздаётся).
- 2026-10-22 (этап 6). Категории доходов — миграция `11b91e8a1fe7`: `categories.kind`, доходные категории во всех спейсах, старые доходы — в «Прочие доходы», `transactions.category_id NOT NULL` вместо проверки «категория только у расхода». Правило 2 промпта: категорию дохода модель выбирает из второго списка, при сомнении — последнюю («Прочие доходы»).
- 2026-10-22 (этап 6). Агент-делитель: если второй вызов не удался, всё сообщение уходит в `pending` и доразбирается целиком. Если делитель не вернул ни одной записи — прежний ответ «Пришлите траты по одной».
- 2026-10-22 (этап 6). Голосовые: файл скачивается по `file_id` при каждом разборе (и при доразборе), сами байты не хранятся; правка reply-ем на карточку принимается только текстом. Пока голосовое не разобрано, в `inbound_messages.text` — «🎤 голосовое».
- 2026-10-22 (этап 6). Прогноз и алерт по темпу округляются до сотен. Алерт по темпу не зависит от `alert_rules` (порог «меньше 80 %» фиксированный) и пишется в `alert_events` с `threshold_pct = 0`; отключается вместе с остальными алертами только удалением бюджета категории.
- 2026-10-22 (этап 6). Сравнение в `/report` и еженедельном отчёте: «К прошлому месяцу» для бюджетного месяца, «К прошлой неделе» для 7 дней, иначе «К предыдущим N дн.»; строка не выводится, если в предыдущем периоде не было ни доходов, ни расходов.
- 2026-10-22. Повтор вызова LLM (7.7) идёт на запасную модель `GEMINI_MODEL_FALLBACK` (по умолчанию `gemini-3.5-flash`): основная — самая дешёвая бесплатная `gemini-3.5-flash-lite` — бывает перегружена (30+ с, 503), из-за чего все сообщения уходили в `pending`. В `inbound_messages.model` пишется модель, которая ответила.
- 2026-10-22. Защита от спама: не больше `RATE_LIMIT_MESSAGES` сообщений на разбор от человека за `RATE_LIMIT_WINDOW_SECONDS` (общий счётчик на все его чаты; новые, голосовые, отредактированные и правки reply-ем). Лишние отбрасываются до вызова LLM и не записываются в `inbound_messages`; на первое лишнее в окне — одно предупреждение, дальше молча. Счётчики в памяти процесса (Redis не используем), после рестарта обнуляются. Доразбор `llm_retry` лимитом не ограничен.
- 2026-10-22. `gemini-3.5-flash-lite` на бесплатном тарифе перегружена (ответы 17–40 с и 503), а у `gemini-3.5-flash` бесплатный лимит — 20 запросов в сутки. Прод переведён на `gemini-3.1-flash-lite` (и для вопросов), `LLM_TIMEOUT_SECONDS` = 15: модель отвечает за 4–13 с, изредка 503 — их закрывает повтор и `llm_retry`. На эталонном наборе 3.1-lite слабее (12/17: чаще подставляет базовую валюту и путает даты). Для автотестов с реальным Gemini локально используется отдельный API-ключ, чтобы не тратить лимиты прода.
- 2026-10-22. Командная разработка (2 разработчика): изменения попадают в `main` только через Pull Request, деплой — только из `main` через Git на сервере (`scripts/deploy.sh`: бэкап БД, `git pull --ff-only`, пересборка, проверка). Папка стека на сервере — чистый клон `main` с read-only deploy key. Регламент — CLAUDE.md, «Team & Production Rules».
- 2026-10-24. Индексы под рабочие запросы (миграция `adad688d43aa`), проверены `EXPLAIN` на 100 тыс. строк. Раньше полным просмотром таблицы шли: поиск записей и добавок одного сообщения (`list_by_source`, на каждом сообщении, правке и доразборе) — `(source_chat_id, source_message_id)`; поиск карточки при правке reply-ем — `(source_chat_id, bot_message_id)`; `/last` — `(space_id, created_at, id)`, обратный проход индекса; добавки периода для статуса бюджета, алертов и экстра-баланса — `budget_allocations (budget_period_id)`; очередь `llm_retry` — частичный `inbound_messages (id) WHERE status = 'pending'` (не растёт вместе с историей); `/family` — `space_members (user_id)`. Все индексы записей частичные (`deleted_at IS NULL`), как и прежние. Индексы на внешние ключи `user_id`, `category_id`, `inbound_message_id` не добавлены: пользователи, категории и входящие сообщения не удаляются (категории архивируются), а выборки по этим колонкам идут внутри спейса и периода по существующим индексам `(space_id, spent_at)` и `(space_id, category_id, spent_at)`.
- 2026-10-24. Группы с топиками (14.2): рабочий топик — `spaces.topic_id` (миграция `49a6d1c489eb`), General хранится как `1`. Выбрать топик — ссылкой, `/set_topic` или кнопкой; поменять — `/set_topic` из нового топика. Фильтр топиков — в `ContextMiddleware`; все отправки в чат спейса идут через `bot/sending.py`, который ставит `message_thread_id`. Выбирать и менять топик может любой участник группы (п. 3 выше). Индекс на `topic_id` не нужен: колонка читается вместе со строкой спейса по уникальному `telegram_chat_id`.
- 2026-10-24. Из приветствия группы убрано напоминание про privacy mode: выключить его может только владелец бота в @BotFather, участникам группы оно ничего не даёт. Настройка бота — в разделе 11 («Настройка бота в BotFather»).
- 2026-10-25. Два языка — русский и английский (раздел 16, миграция `02af5409aa3a`): `users.language`, `spaces.language`, `users.menu_language`, `categories.default_key`. Тексты — пакет `i18n/` вне `bot/`: их используют и сервисы, и пост-обработка LLM. Все, кто уже пользовался ботом, получили `ru`. Определение языка: `ru`, `uk`, `be`, `kk`, `ky`, `uz`, `hy`, `ka` → русский, остальные → английский. Нижнее меню — только в личке; существующим пользователям оно приходит один раз отдельной подсказкой после ответа в личке (с карточкой записи не совместить — у неё inline-кнопки).
- 2026-10-25 (этап 7a). Решение №4 уточнено: разбор — через LLM API, Gemini основной, при сбое — резервные провайдеры по цепочкам `LLM_CHAIN_*` (Groq, Cerebras, Mistral, OpenRouter, DeepSeek); локальных моделей по-прежнему нет. Повтор из 7.7 заменяется роутером с circuit breaker; при прежнем `.env` поведение не меняется. Детали — `specs/llm-fallback.md`.
- 2026-10-25. Нижняя клавиатура (`ReplyKeyboardMarkup`) убрана — мешала быстрому вводу; остались меню команд «/» и inline-кнопки, язык — в онбординге, `/lang` и `/settings`. Тем, у кого она осталась (на проде — 1 пользователь), бот скрывает её `ReplyKeyboardRemove` по отметке `users.menu_language`; колонку не удаляем, она теперь значит «клавиатура осталась».
- 2026-10-25. Суммы выражением: в шаблоне бюджета («Продукты 100+50+200», «Транспорт 1 000 + 500 − 250») и в тексте траты или добавки («такси 100+50», «+100+50 еда»). Отдельной команды «бюджет на одну категорию» и ввода суммы по кнопке категории в боте нет — выражения работают в существующих способах ввода. В тексте траты — только «+» (минус там означает даты и диапазоны); отрицательный итог в шаблоне — ошибка строки.
- 2026-10-25. Технический дашборд — отдельный репозиторий monitoring (Grafana + Prometheus, общий для сервера), не часть бота. Здесь — только контракт доступа к БД: роль `catcash_ro` с правами на отдельные колонки, без текста, сумм и имён (`specs/tech-dashboard.md`, `scripts/grafana_role.sql`). Миграция, меняющая колонку из этого контракта, обновляет его в том же PR.
- 2026-11-01. Контекст переспроса: раньше ответ «да» на вопрос бота разбирался как отдельное сообщение и получал новый переспрос. Теперь ответ на переспрос разбирается вместе с исходным сообщением (8.3; миграция `7b3e1f2c8d45`, колонки `inbound_messages.clarification`, `clarification_message_id`, `answers_inbound_id`). Ответить reply-ем может любой участник группы — запись остаётся за автором исходного сообщения; без reply ответом считается только следующее сообщение того же автора в течение 15 минут, чтобы чужие траты в группе не склеивались с чужим вопросом. Переспросы агента-делителя («не записал: …») и правки reply-ем на карточку контекст не запоминают. Кнопок «Да / Нет» под переспросом нет.

## 16. Языки и меню команд (2026-10-25)

**Язык.** `users.language` — язык бота в личке, `spaces.language` — язык чата спейса: ответы, карточки, отчёты, алерты, итог месяца, CSV, стартовые категории. Личный спейс всегда на языке владельца; семейный создаётся на языке добавившего бота (как валюта и пояс), дальше его меняет любой участник через `/lang`. Новому пользователю язык ставится один раз по `language_code`: `ru`, `uk`, `be`, `kk`, `ky`, `uz`, `hy`, `ka` → `ru`, остальные → `en`; дальше Telegram его не перезаписывает.

**Смена языка.** Кнопка в первом сообщении онбординга (перерисовывает его на другом языке, онбординг продолжается), `/lang` и «🌐 Язык» в `/settings` (выбор из двух кнопок). Подтверждение — на новом языке; меню команд «/» этого чата тоже переключается.

**Стартовые категории.** У каждой — ключ `default_key` (`groceries`, `cafes`, `home`, `transport`, `health`, `entertainment`, `subscriptions`, `gifts`, `other`; доходы — `salary`, `side_jobs`, `refunds`, `interest`, `other_income`), названия на обоих языках — в `i18n`. Новый спейс создаёт их на своём языке; при смене языка спейса категории с ключом переименовываются, эмодзи и `category_id` (а значит, записи и бюджеты) остаются. Свои категории без ключа не трогаются; переименованная пользователем стартовая теряет ключ. Если новое название занято другой категорией, стартовая остаётся со старым. Название личного спейса «Личный» ↔ «Personal» — тоже, если его не меняли.

**Нижней клавиатуры нет.** Постоянное меню под полем ввода (`ReplyKeyboardMarkup`) было в версии `62325ab` и убрано: занимает место и мешает быстрому вводу трат. Все разделы — через меню команд «/» и inline-кнопки. У кого клавиатура осталась в клиенте (`users.menu_language` не пуст), бот её скрывает (`ReplyKeyboardRemove`): в ответах `/start`, `/help`, конце онбординга, подтверждении смены языка — молча, а после ответа на запись, `/budget` или `/report` — одним коротким сообщением «Убрала нижние кнопки — все команды теперь в меню «/»». После этого отметка обнуляется.

**Меню команд «/».** При запуске `set_my_commands`: английский список по умолчанию, русский — для тех же `language_code`, что и автоопределение; отдельные списки для личек и групп. После `/lang` — список на выбранном языке для этого чата.

**LLM.** Сообщения понимаются на любом языке; категории в промпте — на языке спейса; переспрос (`clarification`) — строго на языке спейса; `note` — словами пользователя; голосовое расшифровывается на языке оригинала. Ответы пост-обработки (нет суммы, дата в будущем и т.п.) — из `i18n`.

**Числа, даты, отчёты.** `ru`: «1 200,50», «13 окт»; `en`: «1,200.50», «Oct 13». Периоды `/report` и `/export` понимаются на обоих языках («сентябрь» / «september», «прошлый месяц» / «last month», «неделя» / «week»). CSV: `ru` — «;» и десятичная запятая, `en` — «,» и точка.
