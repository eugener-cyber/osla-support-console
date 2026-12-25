#!/usr/bin/env bash
# Внутренний тестовый стенд: up | down | logs | env | reset (docs/stand.md).
# Повторный up не плодит процессы и переиспользует работающие контейнеры; down гасит только
# процессы стенда по pid и не трогает контейнеры Postgres и Redis.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/stand/.run"
POETRY="${POETRY:-poetry}"
PG=osla-support-pg
REDIS=osla-support-redis
UI=osla-support-ui
PROCESSES=(fake_asu api worker beat console)
PORTS=(8090 8000)

ensure_env() {
  if [[ ! -f "$ROOT/stand/.env.local" ]]; then
    umask 077
    printf 'DJANGO_SECRET_KEY=%s\n' "$(openssl rand -hex 32)" >"$ROOT/stand/.env.local"
    echo "Создан stand/.env.local с ключом стенда"
  fi
}

load_env() {
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/stand/stand.env"
  # shellcheck disable=SC1091
  . "$ROOT/stand/.env.local"
  set +a
}

running() { [[ -f "$RUN/$1.pid" ]] && kill -0 "$(cat "$RUN/$1.pid")" 2>/dev/null; }

container() {
  local name=$1
  shift
  if [[ -z "$(docker ps -q -f "name=^${name}$")" ]]; then
    docker run -d --rm --name "$name" "$@" >/dev/null
    echo "Запущен контейнер $name"
  fi
}

start() {
  local name=$1 dir=$2
  shift 2
  if running "$name"; then
    echo "$name уже работает"
    return
  fi
  # exec: pid в файле — сам процесс, а не обёртка; stdout не держит вывод make.
  (cd "$dir" && exec nohup "$@" >"$RUN/$name.log" 2>&1 </dev/null) &
  echo $! >"$RUN/$name.pid"
  echo "Запущен $name, лог stand/.run/$name.log"
}

wait_port() {
  for _ in $(seq 1 100); do
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return
    sleep 0.2
  done
  echo "Порт $1 не открылся" >&2
  exit 1
}

up() {
  ensure_env
  load_env
  mkdir -p "$RUN"
  container "$PG" -p 127.0.0.1:5432:5432 -e POSTGRES_USER=support \
    -e POSTGRES_PASSWORD=support-local-only -e POSTGRES_DB=support postgres:17
  container "$REDIS" -p 127.0.0.1:6379:6379 redis:7
  until docker exec "$PG" pg_isready -q -U support; do sleep 0.5; done
  if [[ -z "$(docker exec "$PG" psql -U support -tAc \
    "SELECT 1 FROM pg_database WHERE datname = '$POSTGRES_NAME'")" ]]; then
    docker exec "$PG" createdb -U support "$POSTGRES_NAME"
    echo "Создана база $POSTGRES_NAME"
  fi
  local venv
  venv="$("$POETRY" env info -p)"
  local py=("$venv/bin/python")
  (cd "$ROOT/src" && "${py[@]}" manage.py migrate --no-input >/dev/null)
  start fake_asu "$ROOT" "${py[@]}" -m stand.fake_asu
  wait_port 8090
  (cd "$ROOT/src" && "${py[@]}" manage.py core_sync && "${py[@]}" manage.py calendar_sync \
    && "${py[@]}" manage.py help_sync)
  (cd "$ROOT" && "${py[@]}" -m stand.seed_staff)
  start api "$ROOT/src" "${py[@]}" manage.py runserver 127.0.0.1:8000 --noreload
  start worker "$ROOT/src" "$venv/bin/celery" -A project worker -l info
  start beat "$ROOT/src" "$venv/bin/celery" -A project beat -l info \
    -s "$RUN/celerybeat-schedule"
  wait_port 8000
  (cd "$ROOT" && "${py[@]}" -m stand.send_events)
  (cd "$ROOT" && "${py[@]}" -m stand.recount_stages)
  # Консоль: production-сборка (без имитации сервера) за прокси на :8000 для /api и /auth.
  # Один адрес http://localhost:8080 — для браузера, redirect URI Яндекса и ALLOWED_HOSTS
  # (ревью #76, п. 1). По умолчанию прокси — vite preview; STAND_CONSOLE=image запускает
  # образ интерфейса frontend/Dockerfile, как в кластере (#163).
  if [[ "${STAND_CONSOLE:-preview}" == image ]]; then
    docker build -q -t "$UI:stand" "$ROOT/frontend" >"$RUN/console-build.log" 2>&1
    docker rm -f "$UI" >/dev/null 2>&1 || true
    # Сеть хоста, но слушаем только 127.0.0.1, как и остальные процессы стенда (ревью #164).
    docker run -d --rm --name "$UI" --network host -e CONSOLE_API_HOST=127.0.0.1:8000 \
      -e CONSOLE_LISTEN=127.0.0.1:8080 \
      "$UI:stand" >/dev/null
  else
    (cd "$ROOT/frontend" && npm run build --silent >"$RUN/console-build.log" 2>&1)
    start console "$ROOT/frontend" "$ROOT/frontend/node_modules/.bin/vite" preview
  fi
  wait_port 8080
  echo "Стенд работает: SupDesk http://localhost:8080 (вход — «Войти через Яндекс»)"
}

down() {
  for name in "${PROCESSES[@]}"; do
    if running "$name"; then
      kill "$(cat "$RUN/$name.pid")"
      # worker завершает начатые задачи: ждём, пока процесс выйдет, не дольше 15 с.
      for _ in $(seq 1 75); do running "$name" || break; sleep 0.2; done
      echo "Остановлен $name"
    fi
    rm -f "$RUN/$name.pid"
  done
  if [[ -n "$(docker ps -q -f "name=^${UI}$")" ]]; then
    docker rm -f "$UI" >/dev/null
    echo "Остановлен $UI"
  fi
}

logs() { tail -n 30 "$RUN"/*.log; }

# Сброс для сквозных тестов (#141): каждый прогон начинается с одних и тех же данных заглушки.
# Пересоздаёт только базу и Redis-базу стенда, проверив, что это именно они. Файл расписания
# beat остаётся: в нём только время последних запусков периодических задач, а они повторяемы.
reset() {
  ensure_env
  load_env
  if [[ "${ENVIRONMENT:-}" != stand || "${POSTGRES_NAME:-}" != support_stand ]]; then
    echo "Сброс только для стенда: ENVIRONMENT=stand и база support_stand" >&2
    exit 1
  fi
  local redis_db=${REDIS_HOST##*/}
  if [[ ! "$redis_db" =~ ^[1-9][0-9]*$ ]]; then
    echo "Сброс Redis только для отдельной базы стенда, не /0: $REDIS_HOST" >&2
    exit 1
  fi
  down
  if [[ -n "$(docker ps -q -f "name=^${PG}$")" ]]; then
    docker exec "$PG" dropdb -U support --force --if-exists "$POSTGRES_NAME"
    echo "Удалена база $POSTGRES_NAME"
  fi
  if [[ -n "$(docker ps -q -f "name=^${REDIS}$")" ]]; then
    docker exec "$REDIS" redis-cli -n "$redis_db" FLUSHDB >/dev/null
    echo "Очищена база Redis $redis_db"
  fi
  up
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  logs) logs ;;
  env) ensure_env ;;
  reset) reset ;;
  *) echo "Использование: stand/run.sh up|down|logs|env|reset" >&2; exit 2 ;;
esac
