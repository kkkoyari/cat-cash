# CatCash — технический дашборд: контракт подключения (2026-10-25)

## 1. Зачем и границы

Во время разработки нужен экран, где видно, что бот жив и как работает: очередь разбора, LLM-роутер, планировщик, курсы, базовая активность. Сейчас это делается вручную через `psql` и `scripts/llm_stats.sql`.

Сам дашборд — **не часть этого репозитория**. Он живёт в отдельном репозитории `monitoring` (Grafana + Prometheus + node-exporter + cAdvisor, стек `/opt/stacks/monitoring`), который мониторит весь сервер: хост и все контейнеры, включая `catcash-bot-1`. Бот про дашборд не знает: нет ни зависимостей, ни кода, ни эндпоинтов.

Здесь лежит только **контракт подключения**: что дашборд может читать из БД CatCash и что ему показывать нельзя. Контракт меняется вместе со схемой БД, поэтому живёт рядом с миграциями.

## 2. Приватность

SPEC §8.11 и правило «логи без текста и сумм» распространяются на дашборд. На нём нет текста сообщений, ответов модели, сумм, заметок и имён — только счётчики, статусы, задержки и id. Это обеспечивается правами в БД (§3), а не дисциплиной авторов панелей.

## 3. Роль `catcash_ro`

`scripts/grafana_role.sql` выполняет админ БД отдельно для каждой базы (prod `catcash`, dev `catcash_dev`), как подготовку в SPEC §11. Скрипт можно запускать повторно. Пароль берётся из переменной окружения `CATCASH_RO_PASSWORD`: тот же пароль лежит в `.env` стека monitoring.

Роль получает только `SELECT` и только на перечисленные колонки (column-level GRANT). Новые таблицы и колонки ей автоматически не видны, то есть по умолчанию закрыты. `statement_timeout = 10s` защищает общий Postgres от тяжёлого запроса с панели.

| Таблица | Доступные колонки | Закрыто |
| --- | --- | --- |
| `llm_calls` | все (в таблице нет текста и сумм, specs/llm-fallback.md §7.2) | — |
| `job_runs` | все | — |
| `currency_rates` | все | — |
| `inbound_messages` | `id, space_id, user_id, input_kind, status, result_kind, attempts, model, latency_ms, message_sent_at, created_at, updated_at` | `text`, `llm_response`, `voice_file_id`, `chat_id`, `message_id` |
| `transactions` | `id, space_id, user_id, type, created_at, deleted_at` | суммы, валюты, `note`, `raw_text`, категория |
| `spaces` | `id, type, status, language, created_at` | `name`, `telegram_chat_id`, настройки |
| `users` | `id, language, created_at` | имена, `telegram_user_id` |
| `budget_periods` | `id, space_id, status, period_start, period_end, closed_at` | `leftover_snapshot` |

**Правило для изменений схемы.** Если миграция переименовывает или удаляет колонку из этого списка, в том же PR обновляются `scripts/grafana_role.sql` и эта таблица. Дашборды в репозитории monitoring чинятся отдельным PR там. Новую колонку открывают для дашборда только явно, добавив её в обе таблицы.

## 4. Что показывают дашборды CatCash

Сами дашборды (`grafana/dashboards/catcash/*.json`) лежат в репозитории monitoring. Здесь — какие вопросы они должны закрывать.

**Health.** Pending сейчас и возраст самого старого (застрял ли `llm_retry`); failed за 24 ч; сообщения в час по статусу; задержка разбора p50/p95 по `inbound_messages.latency_ms` (цель SPEC §13); LLM ok% за час; свежесть курсов (`max(rate_date)`); последние `period_roll` и `weekly_report` (`job_runs`); последнее входящее сообщение.

**LLM.** Запросы из specs/llm-fallback.md §7.3, плюс исходы во времени по `provider:model`, `rate_limited` и `skipped_open` по провайдерам, p50/p95 по звеньям, токены в сутки, shadow-совпадения.

**Usage (только счётчики).** DAU/WAU по `inbound_messages.user_id`; новые пользователи и спейсы; записи в сутки по `transactions.type`, удаления; доля голосовых; распределение `result_kind`.

Память и перезапуски контейнера бота показывает дашборд «Хост и контейнеры» в monitoring (cAdvisor). Из этого репозитория для него ничего не нужно.

## 5. Не входит

- Эндпоинт `/metrics` в боте (`prometheus_client`). Если понадобится — отдельное решение. Сейчас всё, что нужно, лежит в БД.
- Прямой контроль успеха `backup` и `fx_refresh`: они не пишут в `job_runs`. Свежесть курсов видна по `currency_rates`.
- Алерты — настраиваются в monitoring, не здесь.

## 6. Приёмка

- `scripts/grafana_role.sql` выполнен на `catcash` и `catcash_dev`.
- В Grafana источники `CatCash prod` и `CatCash dev` проходят «Test».
- Под `catcash_ro` `SELECT text FROM inbound_messages` и `SELECT base_amount FROM transactions` дают `permission denied`.

## 7. Журнал решений

- 2026-10-25. Дашборд вынесен в отдельный репозиторий monitoring (общий стек сервера), а не в `dashboard/` этого репозитория: мониторинг нужен всему хосту, и его выкатка не связана с ботом. Здесь остаётся только контракт доступа к БД.
- 2026-10-25. Инструмент — Grafana OSS + Prometheus (node-exporter, cAdvisor): укладывается в память небольшого сервера (~350 МБ на весь стек), конфигурация хранится в Git. Metabase и Superset отложены как слишком тяжёлые (от 1 ГБ).
- 2026-10-25. Доступ к данным — роль с column-level GRANT, а не отдельная схема с view: ни миграций, ни изменений в коде бота.
