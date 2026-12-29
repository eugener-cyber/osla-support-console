# Выкладка из репозитория владельца на git.osla.ru

SupDesk выкладывается из репозитория владельца `evgeniy.redin/osla_console` на git.osla.ru его собственным конвейером (`.gitlab-ci.yml`) и Helm-чартом `deploy/helm/osla-console`. DEV один раз готовит окружение, дальше, [до передачи SupDesk в DEV](adr/0022-self-service-deploy.md#до-и-после-передачи), каждую правку на stage выкладывает владелец, без заявок в DEV. На прод изменения идут через DEV, см. «[Ветки и прод](#ветки-и-прод)». Решение — [ADR-0022](adr/0022-self-service-deploy.md). Образы, процессы и маршруты описаны в [deploy.md](deploy.md), первое развёртывание по шагам — в [rollout.md](rollout.md).

## Как устроено

1. Разработка и ревью — в GitHub, ветка `develop`.
2. `make gitlab-push` отправляет `develop` в репозиторий выкладки: `git push git@git.osla.ru:evgeniy.redin/osla_console.git develop:develop`. SSH-ключ — у владельца или deploy key с правом записи; в репозитории ключа нет. В `main` на git.osla.ru мы не отправляем.
3. Конвейер на git.osla.ru:
   - `check` — `make check` с Postgres и Redis в сервисах задания; проверка интерфейса (`npm run check`);
   - `build` — образы Kaniko без кэша: `$CI_REGISTRY_IMAGE/api:<короткий sha>` и `$CI_REGISTRY_IMAGE/ui:<короткий sha>`;
   - `deploy:stage` — ручная кнопка: `helm upgrade --install --atomic --wait` в namespace стейджинга.
4. Задание без нужных переменных не запускается: пока DEV не выдал доступы, конвейер проверяет код и ничего не собирает.

Чарт ставит:
- API (Deployment и Service `<release>-api`, порт 8000);
- worker;
- beat — строго одна реплика, стратегия Recreate;
- Job миграций — hook до установки и обновления;
- интерфейс (Deployment и Service `<release>-ui`, порт 8080);
- Ingress на интерфейс;
- ConfigMap с переменными;
- NetworkPolicy — выключена, пока DEV не подтвердит метки namespace.

Все поды без root и с корнем только для чтения. Записываемые каталоги — `emptyDir`: `/tmp` у API, worker и beat; `/tmp`, `/etc/nginx/conf.d` и `/var/cache/nginx` у интерфейса (fsGroup 101). Без записываемого `conf.d` nginx интерфейса не стартует: так показал запуск образа с `docker run --read-only`.

Секретов чарт не создаёт. Он подключает готовый Secret из `existingSecret`. Без `existingSecret`, `consoleHost`, `image.repository` и `image.tag` чарт не рендерится. `image.tag` передаётся через `--set-string`: тег из одних цифр иначе станет числом, и чарт его отклонит.

## Ветки и прод

Здесь `main` и `develop` — ветки репозитория на git.osla.ru.

| Ветка | Кто меняет | Куда выкладывается |
|---|---|---|
| `develop` | владелец, командой `make gitlab-push` | stage, кнопкой `deploy:stage` |
| `main`, ветка по умолчанию | DEV, принимая merge request из `develop` | прод, выкладывает DEV |

Выкладки на прод в конвейере нет. Образы он собирает только из `develop`, поэтому для коммита в `main` образа не будет. Какие образы идут на прод и чем их ставить, решает DEV.

### Обычный перенос

1. Владелец обновляет `develop` и проверяет её на stage.
2. На git.osla.ru создаётся merge request `develop` → `main`. Принимает его DEV.

Условия:
- в настройках проекта выбран способ слияния «Merge commit». С «Fast-forward merge» второй перенос не пройдёт;
- squash выключен: иначе у веток не будет общей истории и следующий перенос даст конфликты;
- `develop` после слияния не удаляется;
- `main` в `develop` не вливать, даже если GitLab предлагает это при конфликте. Правку, сделанную прямо в `main`, переносят отдельным PR на GitHub, без истории `main`.

### Первый перенос

У `main` и `develop` пока нет общей истории: `main` появилась вместе с репозиторием. Обычный merge request не сольётся. Один раз нужна промежуточная ветка. Делайте её в отдельном клоне, а не в рабочей копии с GitHub:

```
git clone git@git.osla.ru:evgeniy.redin/osla_console.git osla_console_prod
cd osla_console_prod
git switch --no-track -c first-prod origin/develop
git merge -s ours --allow-unrelated-histories -m "chore: связать main и develop" origin/main
git diff --quiet origin/develop first-prod && echo "содержимое совпадает с develop"
git push origin first-prod
```

Перед слиянием вы должны стоять на `first-prod`: `-s ours` оставляет содержимое текущей ветки. Если проверка не напечатала «содержимое совпадает с develop», не отправляйте ветку.

Дальше создайте merge request `first-prod` → `main` с теми же условиями. После слияния удалите `first-prod`. Следующие переносы идут из `develop` как обычно.

Историю `main` и ветку `first-prod` на GitHub не отправлять.

## NetworkPolicy

`networkPolicy.enabled: true` пускает в API только поды интерфейса. Вебхуки ASU ходят в `/api/internal/` напрямую в Service API, поэтому до включения их источники нужно перечислить в `networkPolicy.apiExtraFrom`, например:

```yaml
networkPolicy:
  enabled: true
  apiExtraFrom:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: <namespace сервисов ASU>
```

Без этого включённая политика молча закроет вебхуки: события Core, HELP и NOTIFICATIONS перестанут доходить. Метки namespace ingress-контроллера (`ingressNamespaceLabels`) тоже подтверждает DEV.

## Переменные конвейера

Владелец задаёт их сам в Settings → CI/CD → Variables, все Protected и Masked, где это возможно.

| Переменная | Тип | Что это | Откуда |
|---|---|---|---|
| `ASU_PYPI_USERNAME`, `ASU_PYPI_TOKEN` | Variable | deploy token проекта SDK с правом `read_package_registry` (ADR-0006) | DEV выдаёт один раз |
| `KUBECONFIG` | File | доступ сервисной учётки к namespace стейджинга | DEV выдаёт один раз |
| `KUBE_NAMESPACE` | Variable | namespace стейджинга | DEV |
| `CONSOLE_HOST` | Variable | внешнее имя SupDesk, например `support.dev.osla.ru` | DEV (DNS) |
| `CONSOLE_VALUES` | File | values чарта для стейджинга: адреса БД, Redis и сервисов ASU, `existingSecret`, `imagePullSecrets` | владелец по данным DEV |

`CI_REGISTRY*` GitLab задаёт сам. `CONSOLE_VALUES` не хранится в публичном репозитории: в нём внутренние адреса.

Пример `CONSOLE_VALUES`:

```yaml
existingSecret: osla-console-secrets
imagePullSecrets:
  - name: gitlab-registry
env:
  POSTGRES_NAME: support
  POSTGRES_USER: support
  POSTGRES_HOST: <хост Postgres>
  REDIS_HOST: redis://<хост Redis>:6379/0
  ASU_S_CORE_HOST: http://<сервис Core>
  CORE_SERVICE_USER_ID: "<id>"
  ASU_S_CATALOG_HOST: http://<сервис CATALOG>
  ASU_S_NOTIFICATIONS_HOST: http://<сервис NOTIFICATIONS>
  YANDEX_CLIENT_ID: <id приложения>
  YANDEX_360_ORG_ID: "<id организации>"
```

## Переменные сервиса

Переменные из `cfg/example.env`. ConfigMap собирает чарт из `env` в values, Secret создаёт DEV. Соответствие обязательных переменных settings.py и чарта проверяет `scripts/check_chart_env.py` (тест и GitHub CI).

| Переменная | Где | Кто задаёт |
|---|---|---|
| `ENVIRONMENT` | ConfigMap | чарт: `stage` |
| `DJANGO_SECRET_KEY` | Secret | DEV: общий ключ подписи JWT (ADR-0006) |
| `DEBUG` | ConfigMap | чарт: `false` |
| `ALLOWED_HOSTS` | ConfigMap | чарт собирает сам: `consoleHost` и имена Service API, через запятую; добавить — `extraAllowedHosts` |
| `POSTGRES_NAME`, `POSTGRES_USER`, `POSTGRES_HOST`, `POSTGRES_PORT` | ConfigMap | владелец по данным DEV |
| `POSTGRES_PASSWORD` | Secret | DEV |
| `REDIS_HOST` | ConfigMap | владелец по данным DEV; только URL `redis://…`, иначе чарт не рендерится |
| `ASU_S_CORE_HOST`, `CORE_SERVICE_USER_ID`, `ASU_S_CATALOG_HOST`, `ASU_S_NOTIFICATIONS_HOST` | ConfigMap | владелец по данным DEV |
| `KB_SOURCE`, `ASU_S_HELP_HOST` | ConfigMap | владелец; `ASU_S_HELP_HOST` — при `KB_SOURCE=help` |
| `SUPPORT_TZ`, `SUPPORT_DAY_START`, `SUPPORT_DAY_END` | ConfigMap | чарт: значения по умолчанию |
| `YANDEX_CLIENT_ID`, `YANDEX_360_ORG_ID` | ConfigMap | владелец (организация OSLA в Яндекс 360) |
| `YANDEX_CLIENT_SECRET`, `YANDEX_360_TOKEN` | Secret | владелец передаёт DEV или кладёт сам, если есть права на Secret |
| `YANDEX_REDIRECT_URI`, `CONSOLE_PUBLIC_URL` | ConfigMap | чарт из `consoleHost`, если не заданы |
| `STAFF_LOGIN_OUTSIDE_HOURS`, `APPLICATION_*`, `WEBHOOK_ERROR_RETENTION_DAYS`, `FEEDBACK_ENABLED`, `STAFF_NETWORKS`, `CORS_ALLOWED_ORIGINS`, `AUDIT_ANCHOR_EMAILS` | ConfigMap | чарт: значения по умолчанию, владелец меняет в `CONSOLE_VALUES` |
| `SITE_INTAKE_TOKENS` | Secret | владелец; пустое значение выключает приём заявок |
| `NUM_PROXIES` | ConfigMap | чарт: `2` — ingress-nginx и nginx интерфейса ([deploy.md](deploy.md)) |
| `GUNICORN_WORKERS`, `GUNICORN_TIMEOUT` | ConfigMap | чарт: `api.gunicorn` |

Секрет в `env` чарт отклоняет: ключи из `secretKeys` должны быть только в Secret.

## Что DEV делает один раз

1. Namespace стейджинга и сервисная учётка с ролью только в этом namespace (пример ниже). Выдать владельцу `KUBECONFIG` этой учётки. Роли нужны:
   - Deployment, Job, Service, Ingress, ConfigMap и NetworkPolicy — ресурсы чарта;
   - Secret — Helm хранит в нём историю релизов (`sh.helm.release.v1.*`): без create, get, list, update и delete не пройдут `helm upgrade --install`, `helm history` и `helm rollback`;
   - Pod и ReplicaSet на чтение — для `--wait`;
   - `pods/log` — разбор ошибок, `pods/exec` — первый администратор.
2. База Postgres и пользователь для SupDesk; Redis (отдельная база или префикс).
3. Secret с ключами `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `YANDEX_CLIENT_SECRET`, `YANDEX_360_TOKEN`, `SITE_INTAKE_TOKENS`.
4. DNS-имя SupDesk и TLS: issuer cert-manager (по умолчанию `letsencrypt-http01`) и класс ingress (`nginx`).
5. Сеть из namespace до Core, CATALOG, NOTIFICATIONS и HELP.
6. Secret для pull образов из `reg.osla.ru/evgeniy.redin/osla_console` в namespace (deploy token проекта с правом `read_registry` выпускает владелец). Раннеры (docker executor) и реестр проекта на git.osla.ru уже работают: первый конвейер 24.12.2026 прошёл `frontend:check` и `build:ui`, образ `ui` загружен в реестр.
7. deploy token SDK с правом `read_package_registry`.
8. Вебхуки ASU — на внутренний адрес `http://<release>-api.<namespace>:8000/api/internal/…`. Снаружи `/api/internal/` закрыт.

Пример роли (`<namespace>` и имя учётки подставляет DEV):

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: osla-console-deploy
  namespace: <namespace>
rules:
  - apiGroups: [""]
    resources: [configmaps, secrets, services]
    verbs: [get, list, watch, create, update, patch, delete]
  - apiGroups: [""]
    resources: [pods, pods/log, events]
    verbs: [get, list, watch]
  - apiGroups: [""]
    resources: [pods/exec]
    verbs: [create]
  - apiGroups: [apps]
    resources: [deployments]
    verbs: [get, list, watch, create, update, patch, delete]
  - apiGroups: [apps]
    resources: [replicasets]
    verbs: [get, list, watch]
  - apiGroups: [batch]
    resources: [jobs]
    verbs: [get, list, watch, create, update, patch, delete]
  - apiGroups: [networking.k8s.io]
    resources: [ingresses, networkpolicies]
    verbs: [get, list, watch, create, update, patch, delete]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: osla-console-deploy
  namespace: <namespace>
subjects:
  - kind: ServiceAccount
    name: osla-console-deploy
    namespace: <namespace>
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: osla-console-deploy
```

Право на все Secret namespace шире, чем нужно Helm: поэтому namespace отдельный, только для SupDesk.

Вариант вместо `KUBECONFIG` — GitLab agent for Kubernetes в namespace стейджинга. Тогда в `deploy:stage` указывается контекст агента, остальное то же.

## Первая выкладка и проверка

1. Задать переменные конвейера.
2. `make gitlab-push`, дождаться `check` и `build`, нажать `deploy:stage`.
3. Завести первого администратора: `kubectl exec deploy/<release>-api -- python manage.py create_admin …` ([deploy.md](deploy.md)).
4. Проверить по разделу «Проверка после выкладки» в [deploy.md](deploy.md) и войти через Яндекс ID.

## Откат

`--atomic` сам откатывает релиз, если поды не поднялись или упали миграции. Вручную: `helm rollback <release> <ревизия> -n <namespace>`.

Миграции идут hook `pre-upgrade` до замены подов: пока выкладка идёт, API и worker прежней версии работают уже с новой схемой. Поэтому каждая миграция обязана быть совместимой с предыдущей версией кода. Колонку или таблицу сначала перестают использовать в коде и только следующей выкладкой удаляют; новая колонка — с значением по умолчанию или допускает NULL.

`helm rollback` не откатывает схему базы: миграции уже применены. Перед выкладкой с миграциями нужна резервная копия базы. Её делает DEV по своему расписанию либо владелец вручную перед кнопкой.

## Запасной путь

Если DEV не даёт доступ к namespace, образы из нашего реестра ставит DEV своим Terraform и общим чартом. Конвейер `check` и `build` остаётся тем же, меняется только выкладка.
