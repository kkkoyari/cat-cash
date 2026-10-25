-- Роль catcash_ro для Grafana: только SELECT и только на нужные колонки (specs/tech-dashboard.md §3).
-- Новые таблицы и колонки ей автоматически не видны. Текста сообщений, ответов модели, сумм
-- и имён она не читает.
--
-- Выполняет админ БД, отдельно для каждой базы (prod и dev), например:
--   CATCASH_RO_PASSWORD='…' psql -U <admin> -d catcash     -v schema=<DB_SCHEMA prod> -f scripts/grafana_role.sql
--   CATCASH_RO_PASSWORD='…' psql -U <admin> -d catcash_dev -v schema=<DB_SCHEMA dev>  -f scripts/grafana_role.sql
-- Пароль берётся из переменной окружения (\getenv, psql 15+), чтобы не попадать в аргументы
-- процесса и историю shell. Скрипт можно запускать повторно.
\set ON_ERROR_STOP on
\getenv ro_password CATCASH_RO_PASSWORD

-- Роль общая для кластера: создаётся один раз, при повторном запуске пароль обновляется.
SELECT format('CREATE ROLE catcash_ro LOGIN PASSWORD %L', :'ro_password')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'catcash_ro') \gexec
SELECT format('ALTER ROLE catcash_ro LOGIN PASSWORD %L', :'ro_password') \gexec
ALTER ROLE catcash_ro SET statement_timeout = '10s';

-- Права на текущую базу и её схему.
GRANT CONNECT ON DATABASE :"DBNAME" TO catcash_ro;
GRANT USAGE ON SCHEMA :"schema" TO catcash_ro;
ALTER ROLE catcash_ro IN DATABASE :"DBNAME" SET search_path = :"schema";
SET search_path = :"schema";

GRANT SELECT ON llm_calls, job_runs, currency_rates TO catcash_ro;
GRANT SELECT (id, space_id, user_id, input_kind, status, result_kind, attempts,
              model, latency_ms, message_sent_at, created_at, updated_at)
  ON inbound_messages TO catcash_ro;          -- без text, llm_response, voice_file_id
GRANT SELECT (id, space_id, user_id, type, created_at, deleted_at)
  ON transactions TO catcash_ro;              -- без сумм, note, raw_text
GRANT SELECT (id, type, status, language, created_at) ON spaces TO catcash_ro;  -- без name
GRANT SELECT (id, language, created_at) ON users TO catcash_ro;                 -- без имён
GRANT SELECT (id, space_id, status, period_start, period_end, closed_at)
  ON budget_periods TO catcash_ro;            -- без leftover_snapshot
