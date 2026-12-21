# Образ интерфейса консоли (ADR-0005, #163): статика из `npm run build` и nginx — единая точка
# входа браузера. nginx отдаёт интерфейс и проксирует /api/ и /auth/ в сервис API, чтобы
# интерфейс и API были на одном origin (кука сессии и CSRF, ADR-0002).
#
# Контекст сборки — каталог frontend/ (свой .dockerignore). Обязательная переменная при запуске:
# CONSOLE_API_HOST — хост и порт сервиса API, например support-api:8000. Необязательная —
# CONSOLE_LISTEN, адрес прослушивания nginx: 8080 по умолчанию, 127.0.0.1:8080 на стенде.

FROM node:22.24.0-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.30.6-alpine
# Шаблон заполняет entrypoint образа (envsubst подставляет только заданные переменные);
# результат заменяет конфиг по умолчанию.
COPY ops/default.conf.template /etc/nginx/templates/default.conf.template
COPY ops/snippets/ /etc/nginx/snippets/
# Исполняемый бит хранится в git: COPY его сохраняет.
COPY ops/05-require-api-host.sh /docker-entrypoint.d/05-require-api-host.sh
COPY --from=build /app/dist /usr/share/nginx/html
ENV CONSOLE_LISTEN=8080
EXPOSE 8080
