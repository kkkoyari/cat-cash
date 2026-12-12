# CatCash — LLM-роутер: резервные провайдеры, circuit breaker, телеметрия, shadow (этап 7a)

Модульный спек к SPEC.md. Правила SPEC.md §0 действуют и здесь: всё, чего нет в этом документе, — вне границ; решения, принятые при реализации, дописываются в §11 этого файла с датой.

## 1. Зачем и границы

Сейчас (SPEC 7.7) `GeminiClient` делает вызов основной модели и один повтор на `GEMINI_MODEL_FALLBACK`. Когда кончается бесплатная квота Gemini или он отвечает 503, оба вызова падают, сообщение уходит в `pending`, и бот не разбирает ничего, пока Gemini не вернётся.

Цель — LLM-слой, который:
- переключается между несколькими провайдерами (Gemini, Groq, Cerebras, Mistral, OpenRouter, DeepSeek);
- временно отключает провайдера, получившего 429/5xx (circuit breaker);
- при ответе, не прошедшем схему, сам повторяет запрос на более сильной модели и сообщает ей ошибку валидации (repair);
- замеряет latency и исход каждого вызова и пишет их в таблицу `llm_calls`;
- по желанию в фоне прогоняет тот же запрос через другую модель и сравнивает результаты (shadow testing).

Роутер — изолированный «сабагент» за существующим протоколом `LLMClient` (`llm/client.py`). Pipeline, parser и `FakeLLM` видят только `generate_json`; меняется лишь аргумент `model` → `purpose` (§3).

Вне границ: локальные модели; команда бота со статистикой (статистика — SQL-запросы из §7); подсчёт стоимости в деньгах; хранение состояния breaker'а между рестартами.

Почему свой роутер, а не фреймворк: LangChain/LangGraph — много абстракций ради одного JSON-вызова; LiteLLM на импорте занимает сотни МБ при лимите бота 300 МБ (SPEC §3), и в 2026 году на PyPI выходили его скомпрометированные релизы; PydanticAI — лишняя зависимость, поверх которой breaker, repair-по-уровням, shadow и телеметрию всё равно пришлось бы писать. Все нужные провайдеры, кроме Gemini, говорят на OpenAI-совместимом `chat/completions`, а валидация и так на Pydantic.

## 2. Провайдеры и адаптеры

Пакет `llm/providers/`. Провайдер — это адаптер плюс описание:

```python
@dataclass(frozen=True)
class ProviderSpec:
    name: str                 # "gemini", "groq", "cerebras", "mistral", "openrouter", "deepseek"
    kind: Literal["gemini", "openai_compat"]
    base_url: str | None      # для openai_compat
    api_key_env: str          # имя переменной с ключом
    json_mode: Literal["json_schema", "json_object"]
    supports_audio: bool
```

Звено цепочки (`Link`) — пара `provider:model`, например `groq:llama-3.3-70b-versatile`. У каждого звена своё состояние здоровья (§5).

| Провайдер | Адаптер | Base URL | json_mode | Аудио |
| --- | --- | --- | --- | --- |
| gemini | `gemini` (google-genai, нынешний `_call_once`) | — | `response_json_schema` | да |
| groq | `openai_compat` | `https://api.groq.com/openai/v1` | json_schema | нет (есть Whisper, §4.4) |
| cerebras | `openai_compat` | `https://api.cerebras.ai/v1` | json_schema | нет |
| mistral | `openai_compat` | `https://api.mistral.ai/v1` | json_schema | нет |
| openrouter | `openai_compat` | `https://openrouter.ai/api/v1` | json_schema | нет |
| deepseek | `openai_compat` | `https://api.deepseek.com` | json_object | нет |

- Адаптер `openai_compat` — на httpx (уже в зависимостях), без SDK OpenAI: `POST {base_url}/chat/completions`, `temperature=0`, сообщения `system` + `user`.
  - `json_schema`: `response_format = {"type": "json_schema", "json_schema": {"name": "result", "schema": <schema>, "strict": true}}`. Если провайдер отвергает схему как неподдерживаемую (400 по схеме), это фиксируется в §11 и провайдер переводится на `json_object`.
  - `json_object`: `response_format = {"type": "json_object"}`, а JSON Schema дописывается в конец системного промпта блоком «Ответ — JSON по схеме: …».
- Ответ любого адаптера проходит `decode_json` (`parse_float=Decimal`) и `validate` вызывающего — Pydantic-модель. Это закрывает слабость режима `json_object`.
- Адаптер возвращает `ProviderResult(data, prompt_tokens, completion_tokens)`; токены — из `usage`, если провайдер их вернул, иначе `None`.
- Ошибки адаптер переводит в единый `CallOutcome` (§5): HTTP 429 и Gemini `RESOURCE_EXHAUSTED` → `rate_limited`; 5xx и Gemini `UNAVAILABLE` → `server_error`; таймаут → `timeout`; прочие 4xx → `client_error`; невалидный JSON → `invalid_json`; провал `validate` → `schema_error`.
- Звено, у провайдера которого нет ключа в `.env`, при старте выбрасывается из цепочек (в лог — одно предупреждение со списком пропущенных звеньев).
- Лимиты бесплатных тарифов и цены сверяются по документации провайдеров при реализации и записываются в §11 с датой. Цифры из обсуждения (например, «1 млн токенов в день у Cerebras», «$2 на DeepSeek хватит на годы») не проверены и в расчётах не используются.

## 3. Конфигурация (.env)

Всё новое попадает в `.env.example` в том же PR.

| Переменная | По умолчанию | Смысл |
| --- | --- | --- |
| `LLM_CHAIN_FAST` | пусто | Упорядоченный список звеньев через запятую для первой попытки |
| `LLM_CHAIN_SMART` | пусто | Звенья для repair (§4.2); пусто — repair идёт по FAST |
| `LLM_CHAIN_QUESTIONS` | пусто | Цепочка для `purpose="questions"`; пусто — FAST |
| `LLM_TRANSCRIBE` | пусто | Звено расшифровки голосовых без Gemini, например `groq:whisper-large-v3-turbo`; пусто — выкл |
| `GROQ_API_KEY`, `CEREBRAS_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY` | пусто | Ключи; нет ключа — звенья провайдера пропускаются |
| `LLM_MAX_ATTEMPTS` | 4 | Максимум вызовов провайдеров на один `generate_json` |
| `LLM_CALL_BUDGET_SECONDS` | 30 | Общий бюджет времени на один `generate_json` |
| `LLM_COOLDOWN_RATE_LIMIT_SECONDS` | 600 | Cooldown после 429 |
| `LLM_COOLDOWN_SERVER_SECONDS` | 300 | Cooldown после 5xx и после серии таймаутов |
| `LLM_SHADOW_CHAIN` | пусто | 1–2 звена для shadow (§6) |
| `LLM_SHADOW_SAMPLE_PCT` | 0 | Доля сообщений для shadow, 0–100; 0 — выкл |
| `LLM_TELEMETRY_KEEP_DAYS` | 30 | Сколько дней хранить `llm_calls` |

Остаются: `GEMINI_API_KEY`, `LLM_TIMEOUT_SECONDS` (таймаут одного вызова провайдера), `LLM_MAX_CONCURRENCY` (общий семафор роутера), `LLM_RETRY_MAX_ATTEMPTS`.

Обратная совместимость: если `LLM_CHAIN_FAST` пуст, он собирается как `gemini:{GEMINI_MODEL},gemini:{GEMINI_MODEL_FALLBACK}`, а `LLM_CHAIN_QUESTIONS` — как `gemini:{GEMINI_MODEL_QUESTIONS}`. Прод без правки `.env` ведёт себя как сейчас. Имена моделей меняются только через `.env`.

Пример для прода:

```
LLM_CHAIN_FAST=gemini:gemini-3.1-flash-lite,groq:llama-3.3-70b-versatile,cerebras:<модель>,mistral:<модель>,openrouter:<модель>:free
LLM_CHAIN_SMART=deepseek:deepseek-chat,gemini:gemini-3.5-flash
LLM_TRANSCRIBE=groq:whisper-large-v3-turbo
```

Изменение протокола:

```python
Purpose = Literal["parse", "correction", "split", "questions"]

class LLMClient(Protocol):
    async def generate_json(
        self, *, purpose: Purpose, system: str, user_text: str,
        schema: dict[str, Any], validate: Callable[[dict[str, Any]], T],
        audio: Audio | None = None,
    ) -> LLMResponse[T]: ...
```

`LLMResponse.model` теперь `"provider:model"` (например `groq:llama-3.3-70b-versatile`); в `inbound_messages.model` (колонка `text`) пишется это значение. Добавляется поле `transcript_by: str | None` — звено расшифровки, если голосовое шло через §4.4.

## 4. Маршрутизация

Класс `LLMRouter` в `llm/router.py` реализует `LLMClient`. Весь вызов — под общим семафором `LLM_MAX_CONCURRENCY`.

### 4.1. Основной цикл

1. Цепочка по `purpose`: `questions` → QUESTIONS, остальные → FAST. Если есть `audio`, из цепочки остаются только звенья с `supports_audio`.
2. Звенья перебираются по порядку. Звено с открытым breaker'ом (§5) пропускается без вызова (событие `skipped_open` в телеметрию, попытка не тратится).
3. Вызов звена с таймаутом `LLM_TIMEOUT_SECONDS`, но не дольше остатка `LLM_CALL_BUDGET_SECONDS`. Осталось меньше секунды — звено не вызывается, и таймаут ему не засчитывается.
4. Успех (JSON прошёл `validate`) → `LLMResponse`.
5. `timeout` / `rate_limited` / `server_error` / `client_error` → следующее звено той же цепочки.
6. `invalid_json` / `schema_error` → repair (§4.2).
7. Кончились звенья, `LLM_MAX_ATTEMPTS` или бюджет времени → `LLMError`. Дальше без изменений SPEC 7.7: `pending`, «⏳ Запишу чуть позже», `llm_retry`. Так сообщения не теряются: их доразберут, когда оживёт хоть одно звено.

### 4.2. Repair при ошибке схемы

- Следующий вызов идёт на первое живое звено SMART (если SMART пуст — на следующее звено FAST). Звенья SMART перебираются по тем же правилам 4.1, общий счётчик попыток и бюджет — те же.
- К системному промпту дописывается блок:
  ```
  Предыдущий ответ не прошёл проверку схемы: <ошибки>.
  Верни JSON строго по схеме.
  ```
  `<ошибки>` — до 5 ошибок Pydantic в виде `путь: тип` (`amount: decimal_parsing`, `category: literal_error`), без значений из ответа и без текста пользователя (текст и так в user-части).
- Repair делается не больше одного раза за вызов: если и SMART вернул невалидное, дальше перебираются оставшиеся звенья SMART без нового блока ошибок.
- Ошибка схемы не открывает breaker (§5), но учитывается в метрике качества.

### 4.3. «Короткое — в быстрое, сложное — в умное»

Отдельного классификатора сложности нет: FAST всегда идёт первым, SMART подключается, только когда быстрая модель не справилась со схемой. Цифры вроде «ответ за 0,2 с» в требования не входят — реальную скорость покажет `llm_calls` (§7).

### 4.4. Голосовые без Gemini

Если все звенья с `supports_audio` пропущены (breaker открыт или исчерпаны) и задан `LLM_TRANSCRIBE`:
1. Голосовое отправляется в `POST {groq}/audio/transcriptions` (`file` = OGG, `model` из звена, `language=ru`).
2. Расшифровка идёт по 4.1 как текст той же цепочки без аудио-фильтра; в ответ модели поле `transcript` подставляется из расшифровки (схема с `transcript` сохраняется).
3. Сбой расшифровки — `LLMError` (дальше `pending`).

Время (2026-12-12). Пока расшифровка доступна (её breaker пропускает вызов), последние 15 с бюджета (но не больше половины) закрыты для аудио-звеньев: две попытки расшифровки по 5 с и 5 с на разбор текста. При бюджете 30 с и зависшей первой модели Gemini бот сразу переходит к расшифровке, вторая модель Gemini не вызывается. Если расшифровка отключена breaker'ом, аудио-звенья получают весь бюджет.

Повторы. Расшифровка повторяется один раз — только после `timeout` и `server_error`; 429, ошибка запроса и пустая расшифровка не повторяются. Для breaker'а обе попытки — один исход (последний): три зависших сообщения подряд или 5xx в обеих попытках отключают расшифровку на `LLM_COOLDOWN_SERVER_SECONDS`. Дальше — `pending` и `llm_retry`: не больше `LLM_RETRY_MAX_ATTEMPTS` раз, затем «не получилось разобрать».

Звено расшифровки имеет своё состояние breaker'а и пишется в телеметрию с `purpose` вызова и `tier='transcribe'`.

## 5. Health & Latency Tracker, circuit breaker

`llm/health.py`, состояние в памяти процесса (как `bot/ratelimit.py`), часы инжектируются для тестов.

Для каждого звена:
- `state`: `closed` / `open` / `half_open`; `open_until`; текущий `cooldown`;
- счётчик таймаутов подряд;
- кольцевой буфер latency последних 50 успешных вызовов → p50/p95 (для лога и §7).

| Исход | Действие |
| --- | --- |
| `ok` | `closed`, сброс счётчика таймаутов и cooldown к базовому |
| `rate_limited` | `open` на `LLM_COOLDOWN_RATE_LIMIT_SECONDS` |
| `server_error` | `open` на `LLM_COOLDOWN_SERVER_SECONDS` |
| `timeout` | +1 к счётчику; 3 подряд → `open` на `LLM_COOLDOWN_SERVER_SECONDS` |
| `client_error`, `invalid_json`, `schema_error` | состояние не меняется |

- После `open_until` звено — `half_open`: пропускается ровно один пробный вызов (остальные параллельные запросы его пропускают). Успех → `closed`; неудача из таблицы → снова `open` с удвоенным cooldown, но не больше 1 часа.
- Если 429 пришёл с `Retry-After`, cooldown = максимум из заголовка и настройки.
- После рестарта все звенья `closed` — осознанное упрощение (Redis не используем). Первый вызов после рестарта к мёртвому провайдеру стоит одну неудачную попытку.
- Раз в 10 минут, если что-то менялось, в лог пишется сводка: звено, состояние, p50/p95, число вызовов — без текста и сумм.

## 6. Shadow testing

Выключен по умолчанию (`LLM_SHADOW_SAMPLE_PCT=0`).

- Только `purpose="parse"` с текстом: голосовые, правки, делитель и вопросы в shadow не идут.
- После успешного основного ответа с вероятностью `LLM_SHADOW_SAMPLE_PCT` % запускается фоновая `asyncio`-задача (ссылки на задачи хранятся в множестве роутера, чтобы GC их не собрал). Свой семафор на 1, вне общего семафора; если shadow уже занят — запрос пропускается, очереди нет. Ответ пользователю и запись от shadow не зависят.
- Каждое звено `LLM_SHADOW_CHAIN` вызывается с тем же system/user/schema, ответ проходит тот же `validate`.
- Сравнение с основным результатом — по полям `intent, amount, currency, category, date, multiple_records` (после той же нормализации: `amount` с округлением до копеек, `currency` в верхнем регистре, категория без учёта регистра). Результат — `agreement`: `{"intent": true, "amount": false, …}` — только булевы флаги, без значений.
- У shadow-звеньев своё состояние breaker'а (ключ `shadow:` + звено): сбои shadow не влияют на основную цепочку. Но квота у провайдера общая — shadow тратит её; держать семплинг низким и не ставить в shadow звено, которое стоит в FAST.
- Приватность: shadow отправляет текст сообщения ещё одному внешнему провайдеру. Включать только на провайдерах, которые по своим условиям не обучаются на данных API; решение о включении фиксируется в §11.
- При остановке бота незавершённые shadow-задачи отменяются.

## 7. Телеметрия

### 7.1. Поток

`llm/` не знает про БД (SPEC: только `repositories/` пишет SQL). Роутер отдаёт события в протокол:

```python
class TelemetrySink(Protocol):
    def record(self, event: CallEvent) -> None: ...  # не блокирует, не бросает
```

`services/llm_telemetry.py` — реализация: `asyncio.Queue` (до 1000 событий, переполнение — событие отбрасывается со счётчиком в лог), фоновая задача пишет пачками раз в 5 секунд или по 50 событий через `repositories/llm_calls.py` в своей сессии, вне транзакции апдейта. Сбой записи теряет метрики, а не сообщения. При остановке очередь дописывается. В тестах — `NullSink` / список в памяти.

### 7.2. Таблица `llm_calls`

| Колонка | Тип | Смысл |
| --- | --- | --- |
| `id` | `bigserial` PK | |
| `created_at` | `timestamptz` UTC, default now | |
| `purpose` | `text` | parse / correction / split / questions |
| `tier` | `text` | fast / smart / questions / transcribe / shadow |
| `provider` | `text` | gemini, groq, … |
| `model` | `text` | имя модели |
| `attempt` | `smallint` | номер попытки в рамках вызова, с 1 |
| `repair` | `boolean` | вызов с блоком ошибок 4.2 |
| `outcome` | `text` | ok / timeout / rate_limited / server_error / client_error / invalid_json / schema_error / skipped_open |
| `latency_ms` | `integer` null | null для `skipped_open` |
| `prompt_tokens`, `completion_tokens` | `integer` null | если провайдер вернул |
| `error_code` | `text` null | «429 RESOURCE_EXHAUSTED», как `_describe` |
| `agreement` | `jsonb` null | только для shadow |
| `call_id` | `uuid` | общий для всех попыток одного `generate_json` (и его shadow) |

Индекс `(created_at)`. Без `space_id`, текста, сумм и ответа модели — по правилу «логи без текста и сумм». Ответ модели, как и раньше, хранится только в `inbound_messages.llm_response`.

Очистка: задача `backup` (раз в сутки) удаляет строки старше `LLM_TELEMETRY_KEEP_DAYS`. Миграция — одна новая таблица; проходит `tests/integration/test_migrations_data.py` (данных в ней нет, `SEED` не меняется).

### 7.3. Запросы для статистики

Кладутся в `scripts/llm_stats.sql` и выполняются через `psql`:

```sql
-- Успехи и скорость по звеньям за сутки
SELECT provider, model, tier,
       count(*) FILTER (WHERE outcome <> 'skipped_open')            AS calls,
       round(avg((outcome = 'ok')::int) FILTER (WHERE outcome <> 'skipped_open') * 100, 1) AS ok_pct,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE outcome = 'ok') AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE outcome = 'ok') AS p95_ms,
       count(*) FILTER (WHERE outcome = 'schema_error')            AS schema_errors,
       count(*) FILTER (WHERE outcome = 'rate_limited')            AS rate_limited
FROM llm_calls
WHERE created_at > now() - interval '1 day'
GROUP BY 1, 2, 3 ORDER BY calls DESC;

-- Как часто спасал repair и fallback
SELECT count(DISTINCT call_id) FILTER (WHERE repair AND outcome = 'ok') AS repaired,
       count(DISTINCT call_id) FILTER (WHERE attempt > 1 AND outcome = 'ok') AS fell_back,
       count(DISTINCT call_id) AS total
FROM llm_calls WHERE tier <> 'shadow' AND created_at > now() - interval '7 days';

-- Shadow: доля совпадений по полям
SELECT provider, model, count(*) AS runs,
       round(avg((agreement->>'intent')::boolean::int) * 100, 1)   AS intent_pct,
       round(avg((agreement->>'amount')::boolean::int) * 100, 1)   AS amount_pct,
       round(avg((agreement->>'category')::boolean::int) * 100, 1) AS category_pct,
       round(avg((agreement->>'currency')::boolean::int) * 100, 1) AS currency_pct,
       round(avg((agreement->>'date')::boolean::int) * 100, 1)     AS date_pct
FROM llm_calls WHERE tier = 'shadow' AND outcome = 'ok'
GROUP BY 1, 2;
```

## 8. Логи

Каждая попытка — одна строка уровня INFO (успех) или WARNING (сбой): `call_id`, `purpose`, `tier`, `provider`, `model`, `attempt`, `outcome`, `latency_ms`, `error_code`. Переход breaker'а — отдельная строка. Ни текста сообщения, ни сумм, ни ответа модели.

## 9. Тесты (дополняют SPEC §12)

- **Unit, роутер** (фейковые провайдеры, инжектируемые часы): порядок звеньев; пропуск звена без ключа; голосовое — только audio-звенья; расшифровка через `LLM_TRANSCRIBE`, когда audio-звенья открыты; `schema_error` → вызов SMART с блоком ошибок без значений; repair не больше одного раза; лимит попыток и бюджет времени; `LLMError`, когда все звенья мертвы; обратная совместимость конфига (пустой `LLM_CHAIN_FAST` → цепочка из `GEMINI_MODEL*`).
- **Unit, breaker**: все переходы таблицы §5; half_open пропускает один вызов; удвоение cooldown с потолком 1 час; `Retry-After`.
- **Unit, shadow**: семплинг 0 и 100; занятый семафор — пропуск; сравнение полей с нормализацией; сбой shadow не влияет на основной ответ и основной breaker.
- **Unit, адаптер `openai_compat`** через `httpx.MockTransport`: тело запроса в режимах json_schema и json_object (схема в промпте); 429, 503, таймаут, мусор вместо JSON → правильный `CallOutcome`; токены из `usage`.
- **Integration**: sink пишет события в `llm_calls`; очистка старых строк в `backup`; миграция проходит `test_migrations_data.py`.
- **Handler-тесты**: `FakeLLM` принимает `purpose` вместо `model`; поведение pipeline не меняется.
- **`-m llm`**: эталонный набор SPEC 7.5 параметризуется по каждому звену из `LLM_CHAIN_FAST`, `LLM_CHAIN_SMART`, `LLM_CHAIN_QUESTIONS`, у провайдера которого есть ключ; итог — таблица «звено → N/M» в выводе. Модель попадает в FAST только после этого прогона; результаты — в §11.

## 10. Этапы и приёмка

**7a.1. Адаптеры, роутер, breaker, конфиг.**
Приёмка: при пустом `GEMINI_API_KEY` (или ключе с исчерпанной квотой) сообщение «такси 1200» на dev-боте разбирает следующее звено и приходит обычная карточка; после 429 Gemini не вызывается `LLM_COOLDOWN_RATE_LIMIT_SECONDS`; прод с прежним `.env` работает как раньше; голосовое при выключенном Gemini расшифровывается через Groq.

**7a.2. Repair.**
Приёмка: unit-тест с фейковым FAST, возвращающим невалидный JSON, получает ответ от SMART, и блок ошибок в промпте не содержит значений.

**7a.3. Телеметрия.**
Приёмка: после десятка сообщений на dev-боте `scripts/llm_stats.sql` показывает звенья с `ok_pct` и p50/p95; строки старше `LLM_TELEMETRY_KEEP_DAYS` удаляются задачей `backup`.

**7a.4. Shadow.**
Приёмка: при `LLM_SHADOW_SAMPLE_PCT=100` каждое текстовое сообщение даёт строку `tier='shadow'` с `agreement`; время ответа пользователю не растёт (shadow после ответа).

Каждый подэтап — отдельный коммит в ветке `feat/llm-router`; в `main` — через PR по правилам CLAUDE.md, с прогоном полного `uv run pytest`.

## 11. Журнал решений

- 2026-10-22. Свой роутер вместо LangChain/LangGraph/LiteLLM/PydanticAI (§1). Провайдеры: Gemini (основной), Groq, Cerebras, Mistral, OpenRouter `:free`, DeepSeek (платный, небольшое пополнение). Спек — отдельным файлом `specs/llm-fallback.md`, в SPEC.md — ссылка и запись в §15.
- 2026-10-25 (реализация 7a.1–7a.4). Очистка `llm_calls` — отдельная ежедневная задача `llm_calls_cleanup` (03:30 UTC), а не часть `backup`: `backup` работает через `pg_dump` без сессии SQLAlchemy, а повтор удаления безвреден, поэтому `job_runs` не нужен.
- 2026-10-25. `json_schema` у OpenAI-совместимых провайдеров отправляется с `strict: false`: строгий режим требует `additionalProperties: false` и запрещает `format: date` в схеме, а ответ всё равно проверяет Pydantic. Если модель отвечает 400/404/422 на запрос с `json_schema`, адаптер сразу повторяет его в режиме `json_object` и запоминает это для модели до рестарта (одна попытка в счёте роутера). `propertyOrdering` (расширение Gemini) из схемы для них убирается.
- 2026-10-25. Расшифровка голосового (4.4) не тратит попытку из `LLM_MAX_ATTEMPTS`, но укладывается в общий бюджет времени. Текстовая цепочка после расшифровки — звенья той же цепочки без аудио (если таких нет — вся цепочка); `transcript` в ответе подменяется расшифровкой.
- 2026-10-25. При пустом `LLM_CHAIN_FAST` и пустом `LLM_CHAIN_QUESTIONS` цепочка вопросов — `gemini:{GEMINI_MODEL_QUESTIONS}` и запасная модель, как у прежнего `GeminiClient`. Неизвестное имя провайдера в любой цепочке — ошибка при старте.
- 2026-10-25. Аргумент таймаута у адаптеров — `timeout_s` (ruff ASYNC109 запрещает имя `timeout` у async-функций). `scripts/llm_stats.sql` — три запроса из 7.3, проверены на Postgres 16.
- 2026-10-25. Golden-набор (`-m llm`) параметризуется звеньями `LLM_CHAIN_FAST/SMART/QUESTIONS` (или прежней цепочкой Gemini) с ключом; каждое звено — роутер из одного звена с одной попыткой. Голосовой тест — только для звеньев Gemini.
- 2026-10-25. Эталонный набор (21 пример, `-m llm`) на бесплатных ключах: `gemini:gemini-3.5-flash-lite` 20/21 (~1,3 с), `groq:openai/gpt-oss-120b` 19/21 (~1,3 с), `groq:qwen/qwen3.8-27b` 18/21 (~0,6 с), `openrouter:dots-studio/dots-3-note-preview:free` 15/21 (~5 с, подставляет RUB), `mistral:ministral-14b-latest` 9/21 и `ministral-8b-latest` 5/21 (подставляют базовую валюту). `gemini:gemini-3.1-flash-lite` в тот день отвечала 503 на 15 запросов из 21. На бесплатном тарифе Mistral `mistral-small`, `mistral-medium` и `magistral` отвечают 429 всегда; у OpenRouter бесплатные модели упираются в общий лимит провайдера (`gemma-4` — 429 у Google, `nemotron` — 404 у Nvidia). Голосовое через Groq Whisper + `gpt-oss-120b` разобрано верно за ~1,1 с. Выбрано: FAST — `gemini-3.5-flash-lite`, `gpt-oss-120b`, `qwen3.8-27b`, `gemini-3.1-flash-lite`, `dots-3-note:free`; SMART — `gemini-3.5-flash`, `gpt-oss-120b`; Mistral в цепочки не входит.
- 2026-12-12. Голосовые на проде зависли на 15 минут: аудио-запросы Gemini висели, два таймаута по 15 с съедали весь бюджет, Whisper получал 0,1 с, а три таких «таймаута» отключали и его. Решение — резерв времени и одна повторная попытка расшифровки (4.4) и запрет вызова, когда осталось меньше секунды (4.1). Числа — константы в `llm/router.py`, новых переменных `.env` нет.
