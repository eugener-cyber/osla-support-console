#!/bin/sh
# Без адреса API образ не стартует: иначе /api/ и /auth/ молча уходили бы в никуда.
# Формат — хост:порт, без схемы и пути (подставляется в блок upstream).
set -eu
if ! printf '%s' "${CONSOLE_API_HOST:-}" | grep -Eq '^[A-Za-z0-9.-]+:[0-9]{1,5}$'; then
  echo "CONSOLE_API_HOST не задан или задан неверно: нужен хост:порт сервиса API, например support-api:8000" >&2
  exit 1
fi
if ! printf '%s' "${CONSOLE_LISTEN:-}" | grep -Eq '^([0-9.]+:)?[0-9]{1,5}$'; then
  echo "CONSOLE_LISTEN задан неверно: нужен порт или адрес:порт, например 127.0.0.1:8080" >&2
  exit 1
fi
