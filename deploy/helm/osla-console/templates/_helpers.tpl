{{/* Имя ресурсов — имя релиза: <release>-api, <release>-ui и т. д. */}}
{{- define "osla-console.name" -}}
{{- .Release.Name | trunc 50 | trimSuffix "-" -}}
{{- end -}}

{{- define "osla-console.labels" -}}
app.kubernetes.io/name: osla-console
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/* Селектор компонента: include "osla-console.selector" (list . "api") */}}
{{- define "osla-console.selector" -}}
app.kubernetes.io/name: osla-console
app.kubernetes.io/instance: {{ (index . 0).Release.Name }}
app.kubernetes.io/component: {{ index . 1 }}
{{- end -}}

{{- define "osla-console.image" -}}
{{- $root := index . 0 -}}
{{- $repo := required "image.repository обязателен" $root.Values.image.repository -}}
{{- $tag := required "image.tag обязателен" $root.Values.image.tag -}}
{{- if not (kindIs "string" $tag) -}}
{{- fail "image.tag должен быть строкой: передавайте через --set-string" -}}
{{- end -}}
{{- printf "%s/%s:%s" (trimSuffix "/" $repo) (index . 1) $tag -}}
{{- end -}}

{{- define "osla-console.secretName" -}}
{{- required "existingSecret обязателен: Secret с ключами из secretKeys" .Values.existingSecret -}}
{{- end -}}

{{/*
Данные ConfigMap — одна основа для обычного <release>-env и hook-копии <release>-env-migrate.
ALLOWED_HOSTS — список через запятую (settings._hosts отклоняет JSON): внешнее имя и имена Service API,
по которым ходят пробы и вебхуки ASU.
*/}}
{{- define "osla-console.envData" -}}
{{- $name := include "osla-console.name" . -}}
{{- $host := required "consoleHost обязателен" .Values.consoleHost -}}
{{- $api := printf "%s-api" $name -}}
{{- $ns := .Release.Namespace -}}
{{- $hosts := list $host $api (printf "%s.%s" $api $ns) (printf "%s.%s.svc" $api $ns) (printf "%s.%s.svc.cluster.local" $api $ns) -}}
{{- with .Values.extraAllowedHosts -}}
{{- if or (contains "[" .) (contains "\"" .) }}{{ fail "extraAllowedHosts: список через запятую, а не JSON" }}{{ end -}}
{{- $hosts = append $hosts . -}}
{{- end -}}
{{- $env := deepCopy .Values.env -}}
{{- if not $env.YANDEX_REDIRECT_URI }}{{ $_ := set $env "YANDEX_REDIRECT_URI" (printf "https://%s/auth/yandex/callback/" $host) }}{{ end -}}
{{- if not $env.CONSOLE_PUBLIC_URL }}{{ $_ := set $env "CONSOLE_PUBLIC_URL" (printf "https://%s" $host) }}{{ end -}}
{{- /* Обязательные в settings.py: пустое значение — ошибка рендера, а не падение Job миграций. */ -}}
{{- $needed := list "ENVIRONMENT" "POSTGRES_NAME" "POSTGRES_USER" "POSTGRES_HOST" "POSTGRES_PORT" "REDIS_HOST" "ASU_S_CORE_HOST" "CORE_SERVICE_USER_ID" "ASU_S_CATALOG_HOST" "ASU_S_NOTIFICATIONS_HOST" "YANDEX_CLIENT_ID" "YANDEX_360_ORG_ID" "SUPPORT_TZ" "SUPPORT_DAY_START" "SUPPORT_DAY_END" -}}
{{- if eq (toString $env.KB_SOURCE) "help" }}{{ $needed = append $needed "ASU_S_HELP_HOST" }}{{ end -}}
{{- range $key := $needed -}}
{{- if not (toString (get $env $key)) }}{{ fail (printf "env.%s обязателен" $key) }}{{ end -}}
{{- end -}}
{{- $redis := toString $env.REDIS_HOST -}}
{{- if and $redis (not (hasPrefix "redis://" $redis)) (not (hasPrefix "rediss://" $redis)) -}}
{{- fail "env.REDIS_HOST: ожидается URL redis://<хост>:6379/0" -}}
{{- end -}}
{{- range $key := .Values.secretKeys -}}
{{- if hasKey $env $key }}{{ fail (printf "env.%s — секрет, задайте его в existingSecret" $key) }}{{ end -}}
{{- end }}
ALLOWED_HOSTS: {{ join "," $hosts | quote }}
GUNICORN_WORKERS: {{ .Values.api.gunicorn.workers | quote }}
GUNICORN_TIMEOUT: {{ .Values.api.gunicorn.timeout | quote }}
{{- range $key, $value := $env }}
{{ $key }}: {{ toString $value | quote }}
{{- end }}
{{- end -}}

{{/* Переменные окружения всех подов API-образа: ConfigMap и Secret. */}}
{{- define "osla-console.envFrom" -}}
- configMapRef:
    name: {{ index . 1 }}
- secretRef:
    name: {{ include "osla-console.secretName" (index . 0) }}
{{- end -}}

{{- define "osla-console.podSecurity" -}}
runAsNonRoot: true
runAsUser: {{ . }}
runAsGroup: {{ . }}
fsGroup: {{ . }}
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "osla-console.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: ["ALL"]
{{- end -}}
