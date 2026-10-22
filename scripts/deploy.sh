#!/usr/bin/env bash
# Выкатка на прод — только из main и только через Git (CLAUDE.md, Team & Production Rules).
# Запускается НА СЕРВЕРЕ из папки стека:
#   ssh root@204.168.240.173 'cd /opt/stacks/catcash && ./scripts/deploy.sh'
# Шаги: проверка чистого main -> бэкап БД -> git pull --ff-only -> сборка -> тег образа
# коммитом -> перезапуск (миграции применяются при старте) -> проверка.
set -euo pipefail
cd "$(dirname "$0")/.."

branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$branch" != "main" ]; then
  echo "Сервер не на main (сейчас: $branch) — деплой запрещён." >&2
  exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
  echo "В папке стека есть изменения в обход Git — деплой запрещён:" >&2
  git status --short >&2
  exit 1
fi

old=$(git rev-parse --short HEAD)
echo "== бэкап БД (до деплоя, коммит $old)"
backup_py='
import asyncio
from catcash.config import get_settings
from catcash.scheduler.jobs import backup
s = get_settings()
path = asyncio.run(backup(s.database_url, s.db_schema, s.backup_dir, s.backup_keep_days))
if path is None:
    raise SystemExit("бэкап не удался")
print(path)
'
if [ -n "$(docker compose ps -q bot 2>/dev/null)" ]; then
  path=$(docker compose exec -T bot python -c "$backup_py" | tail -1)
else
  path=$(docker compose run --rm --no-deps -T bot python -c "$backup_py" | tail -1)
fi
docker compose run --rm --no-deps -T --entrypoint sh bot -c "cp '$path' /backups/predeploy-$old.sql.gz"
echo "бэкап: /backups/predeploy-$old.sql.gz"

echo "== git pull"
git pull --ff-only origin main
new=$(git rev-parse --short HEAD)

echo "== сборка $new"
docker compose build
docker tag catcash-bot:latest "catcash-bot:$new"
# Всегда пересоздаём контейнер: пересборка того же кода даёт новый ID образа (containerd),
# и без --force-recreate compose оставил бы работать старый образ.
docker compose up -d --force-recreate

echo "== проверка"
sleep 20
running_image=$(docker inspect catcash-bot-1 --format '{{.Image}}')
built_image=$(docker image inspect "catcash-bot:$new" --format '{{.Id}}')
state=$(docker inspect catcash-bot-1 --format '{{.State.Status}} restarts={{.RestartCount}}')
echo "контейнер: $state"
docker compose exec -T bot alembic current | tail -1
if [ "$running_image" != "$built_image" ] || [[ "$state" != "running restarts=0" ]]; then
  echo "Контейнер не поднялся на $new — смотрите: docker compose logs --tail 100 bot" >&2
  exit 1
fi
echo "Готово: прод на $new (было $old), бэкап до деплоя — /backups/predeploy-$old.sql.gz"
