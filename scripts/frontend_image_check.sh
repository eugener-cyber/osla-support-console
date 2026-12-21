#!/usr/bin/env bash
# Проверка образа интерфейса frontend/Dockerfile (ADR-0005, #163): пользователь, обязательный
# адрес API, раздача статики с защитными заголовками, прокси в API, закрытые маршруты и их
# обходы, лимит тела, проверка живости.
#
# Нужны Docker и python3. Вместо API — эхо-заглушка на адресе шлюза сети docker: она отвечает
# JSON с путём и заголовками запроса и пишет каждый путь в журнал.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${IMAGE:-osla-support-frontend:check}"
PORT="${PORT:-18080}"
NAME="osla-support-frontend-check"
WORK="$(mktemp -d)"
STUB_PID=""
BASE="http://127.0.0.1:$PORT"

fail() { echo "ОШИБКА: $*" >&2; exit 1; }
cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  [ -n "$STUB_PID" ] && kill "$STUB_PID" 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT

docker build -q -t "$IMAGE" "$ROOT/frontend" >/dev/null
echo "образ собран: $IMAGE"

[ "$(docker run --rm --entrypoint id "$IMAGE" -u)" != 0 ] || fail "nginx работает от root"

for bad in "" "http://api:8000" "api:8000/x" "api"; do
  if timeout 30 docker run --rm -e CONSOLE_API_HOST="$bad" "$IMAGE" >/dev/null 2>&1; then
    fail "контейнер стартовал с CONSOLE_API_HOST='$bad'"
  fi
done
if timeout 30 docker run --rm -e CONSOLE_API_HOST=api:8000 -e CONSOLE_LISTEN="0.0.0.0" "$IMAGE" >/dev/null 2>&1; then
  fail "контейнер стартовал с неверным CONSOLE_LISTEN"
fi
docker run --rm -e CONSOLE_API_HOST=127.0.0.1:1 -e CONSOLE_LISTEN=127.0.0.1:8080 --entrypoint sh "$IMAGE" \
  -c '/docker-entrypoint.sh nginx -T 2>/dev/null' | grep -qE '^\s*listen 127\.0\.0\.1:8080;' \
  || fail "CONSOLE_LISTEN не попал в конфиг nginx"
echo "без верного CONSOLE_API_HOST и CONSOLE_LISTEN контейнер не стартует; адрес прослушивания задаётся"

GATEWAY="$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')"
STUB_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("",0)); print(s.getsockname()[1])')"
cat >"$WORK/stub.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = sys.argv[3]

class Echo(BaseHTTPRequestHandler):
    def reply(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        with open(LOG, "a", encoding="utf-8") as log:
            log.write(self.path + "\n")
        body = json.dumps({"path": self.path, "headers": dict(self.headers)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = reply

    def log_message(self, *args):
        pass

HTTPServer((sys.argv[1], int(sys.argv[2])), Echo).serve_forever()
PY
: >"$WORK/stub.log"
python3 "$WORK/stub.py" "$GATEWAY" "$STUB_PORT" "$WORK/stub.log" &
STUB_PID=$!

docker run -d --name "$NAME" -p "127.0.0.1:$PORT:8080" --add-host api.check:"$GATEWAY" \
  -e CONSOLE_API_HOST="api.check:$STUB_PORT" "$IMAGE" >/dev/null
for _ in $(seq 1 30); do
  curl -sf "$BASE/frontend-health" >/dev/null 2>&1 && break
  sleep 1
done
[ "$(curl -s "$BASE/frontend-health")" = ok ] || fail "/frontend-health не отвечает"

# Код ответа и заголовки; путь передаётся как есть (--path-as-is).
status() { curl -s --path-as-is -o /dev/null -w '%{http_code}' "$@"; }
headers() { curl -s --path-as-is -D - -o "$WORK/body" "$@" | tr -d '\r'; }
has() { grep -qiF -- "$2" <<<"$1" || fail "$3: нет «$2»"; }

check_static() {
  local h
  h="$(headers "$BASE$1")"
  has "$h" "HTTP/1.1 200" "$1"
  has "$h" "Content-Security-Policy: default-src 'self'; script-src 'self'" "$1"
  has "$h" "frame-ancestors 'none'" "$1"
  has "$h" "X-Frame-Options: DENY" "$1"
  has "$h" "X-Content-Type-Options: nosniff" "$1"
  has "$h" "Referrer-Policy: same-origin" "$1"
  has "$h" "Strict-Transport-Security: max-age=31536000" "$1"
  has "$h" "$2" "$1"
}
check_static / "Cache-Control: no-cache"
grep -q '<div id="root">' "$WORK/body" || fail "/ отдаёт не index.html"
check_static /companies/x "Cache-Control: no-cache"
grep -q '<div id="root">' "$WORK/body" || fail "маршрут интерфейса отдаёт не index.html"
ASSET="$(curl -s "$BASE/" | grep -oE '/assets/[^"]+\.js' | head -1)"
[ -n "$ASSET" ] || fail "в index.html нет скрипта из /assets/"
check_static "$ASSET" "immutable"
echo "статика: index.html, маршруты интерфейса, /assets/ и защитные заголовки"

# Прокси: Host сохранён, адрес клиента дописан к цепочке, схема по умолчанию своя.
curl -s -H 'Host: console.test:8443' -H 'X-Forwarded-For: 203.0.113.9' "$BASE/api/v1/me/" >"$WORK/echo"
python3 - "$WORK/echo" <<'PY' || fail "прокси /api/v1/ передал не то"
import json, sys
echo = json.load(open(sys.argv[1]))
h = {k.lower(): v for k, v in echo["headers"].items()}
assert echo["path"] == "/api/v1/me/", echo["path"]
assert h["host"] == "console.test:8443", h["host"]
assert h["x-forwarded-for"].startswith("203.0.113.9, "), h["x-forwarded-for"]
assert h["x-forwarded-proto"] == "http", h.get("x-forwarded-proto")
PY
for path in /auth/logout/ /api/intake/v1/applications/ /api/docs/; do
  [ "$(status -X POST "$BASE$path")" = 200 ] || fail "$path не дошёл до API"
  grep -qxF "$path" "$WORK/stub.log" || fail "$path нет в журнале заглушки"
done
echo "прокси: /api/v1/, /auth/, /api/intake/, /api/docs/; Host и X-Forwarded-For"

# Код входа из адреса возврата Яндекса не должен попасть в журнал nginx.
curl -s -o /dev/null "$BASE/auth/yandex/callback/?code=secret-code-163&state=secret-state-163"
grep -q "/auth/yandex/callback/" "$WORK/stub.log" || fail "возврат от Яндекса не дошёл до API"
sleep 1
docker logs "$NAME" 2>&1 | grep -q "/auth/yandex/callback/" || fail "запроса нет в журнале nginx"
if docker logs "$NAME" 2>&1 | grep -q "secret-"; then fail "строка запроса попала в журнал nginx"; fi
echo "журнал nginx: без строки запроса"

# Закрытые маршруты и обходы: ответ 400 или 404, до API не доходят.
: >"$WORK/stub.log"
for path in /api/internal/v1/webhooks/events/ /api//internal/v1/webhooks/events/ \
  /api/./internal/v1/webhooks/events/ /api/%69nternal/v1/webhooks/events/ \
  /api%2Finternal/v1/webhooks/events/ /api/v1/../internal/v1/webhooks/events/ \
  /api/v1/%2e%2e/internal/v1/webhooks/events/ /api/v1/..%2Finternal/v1/webhooks/events/ \
  /api/other/ /api/v1//me/; do
  code="$(status -X POST "$BASE$path")"
  case "$code" in 400 | 404) ;; *) fail "$path: ответ $code, ждали 400 или 404" ;; esac
done
[ ! -s "$WORK/stub.log" ] || fail "до API дошли закрытые пути: $(tr '\n' ' ' <"$WORK/stub.log")"
echo "закрытые маршруты и обходы: 400/404, до API не дошли"

head -c 1100000 /dev/zero >"$WORK/big"
[ "$(status -X POST --data-binary @"$WORK/big" "$BASE/api/v1/tickets/")" = 413 ] \
  || fail "тело больше 1 МБ не отклонено"
echo "тело больше 1 МБ: 413"

echo "образ интерфейса в порядке"
