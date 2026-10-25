-- Статистика LLM-роутера (specs/llm-fallback.md, 7.3).
-- Запуск: psql "postgresql://<пользователь>@<хост>/catcash" -v ON_ERROR_STOP=1 -c "SET search_path = <DB_SCHEMA>" -f scripts/llm_stats.sql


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
