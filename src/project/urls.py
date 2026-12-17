"""Корневые маршруты: проверки работоспособности SDK и версионный API."""

from django.urls import include, path

from support.webhooks.views import SafeWebhookEventView

urlpatterns = [
    # /health/ и /ready/ — без токена (ADR-0006).
    path("", include("asu_s_sdk.django.health.urls")),
    path("api/v1/", include(("project.api.v1.urls", "v1"), namespace="v1")),
    path("api/docs/", include("project.api.docs")),
    # Вебхуки SDK от других сервисов ASU, по внутреннему токену. Подписки SDK не подключены:
    # консоль ни на что не подписывает другие сервисы (ADR-0008).
    path("api/internal/v1/webhooks/events/", SafeWebhookEventView.as_view(), name="webhook-events"),
]
