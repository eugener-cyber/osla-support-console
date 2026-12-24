#!/usr/bin/env bash
# Проверка образа Dockerfile.ci (ADR-0014): сборка, пользователь, отсутствие секрета SDK в образе,
# миграции, /health/ и /ready/, версия, старт worker и beat.
# Процессы сервиса запускаются как в Kubernetes (#273): корень только для чтения, записываемый только /tmp.
#
# Нужны Docker, Postgres и Redis из `make services` на 127.0.0.1 и файл pypi.env в корне
# репозитория (POETRY_HTTP_BASIC_GITLAB_PYPI_USERNAME/PASSWORD). Значения из pypi.env скрипт
# не печатает. Контейнеры — в сети хоста, адреса из cfg/test.env.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${IMAGE:-osla-support-console:check}"
PORT="${PORT:-18000}"
NAME="osla-support-image-check"
LOG="$(mktemp)"
cd "$ROOT"

[ -f pypi.env ] || { echo "нет pypi.env: учётные данные реестра SDK (см. docs/deploy.md)" >&2; exit 2; }

fail() { echo "ОШИБКА: $*" >&2; exit 1; }
SECRETS="$(mktemp)"
cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  # Промежуточный образ этапа builder содержит слой с pypi.env: локально он не нужен.
  docker image prune -f --filter label=osla-support-console.stage=builder >/dev/null 2>&1 || true
  rm -f "$LOG" "$SECRETS"
}
trap cleanup EXIT

docker build -q -f Dockerfile.ci -t "$IMAGE" . >/dev/null
echo "образ собран: $IMAGE"

# Как в чарте: readOnlyRootFilesystem и emptyDir на /tmp.
READ_ONLY=(--read-only --tmpfs /tmp)
run() { docker run --rm "${READ_ONLY[@]}" --network host --env-file cfg/test.env "$IMAGE" "$@"; }

[ "$(docker run --rm "$IMAGE" id -u)" = 10001 ] || fail "процесс работает не от UID 10001"
docker run --rm "$IMAGE" sh -c '! find / -xdev -name pypi.env 2>/dev/null | grep -q .' \
  || fail "pypi.env попал в образ"
# Значения из pypi.env не должны встречаться в метаданных образа. Значения передаются grep
# файлом (-f), а не аргументом: так их не видно в списке процессов; grep -q ничего не печатает.
grep -E '^[A-Z_]+=.' pypi.env | cut -d= -f2- >"$SECRETS"
for meta in history inspect; do
  if [ "$meta" = history ]; then out="$(docker history --no-trunc "$IMAGE")"; else out="$(docker inspect "$IMAGE")"; fi
  if printf '%s' "$out" | grep -qFf "$SECRETS"; then fail "значение из pypi.env видно в docker $meta"; fi
done
echo "секрета в образе нет, пользователь 10001"

expected="$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["tool"]["poetry"]["version"])')"
actual="$(run python -c 'import django, os; os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings"); django.setup(); from django.conf import settings; print(settings.VERSION)')"
[ "$actual" = "$expected" ] || fail "версия в образе $actual, в pyproject.toml $expected"
echo "версия $actual"

run python manage.py migrate --noinput >/dev/null
echo "миграции применены"

docker run -d --name "$NAME" "${READ_ONLY[@]}" --network host --env-file cfg/test.env \
  -e GUNICORN_BIND="127.0.0.1:$PORT" "$IMAGE" >/dev/null
for path in health ready; do
  for _ in $(seq 30); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://localhost:$PORT/$path/" || true)"
    [ "$code" = 200 ] && break
    sleep 1
  done
  [ "$code" = 200 ] || { docker logs "$NAME" >&2; fail "/$path/ ответил $code"; }
  echo "/$path/ — 200"
done

for proc in "worker -l info" "beat -l info -s /tmp/celerybeat-schedule"; do
  set +e
  run timeout 8 celery -A project $proc >"$LOG" 2>&1
  status=$?
  set -e
  # 124 — остановлен по таймауту, то есть успешно стартовал и работал.
  [ "$status" = 124 ] || { cat "$LOG" >&2; fail "celery ${proc%% *} завершился с кодом $status"; }
  echo "celery ${proc%% *} стартует"
done
echo "образ в порядке, корень только для чтения"
