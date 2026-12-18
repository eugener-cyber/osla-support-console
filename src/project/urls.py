"""Корневые маршруты: проверки работоспособности SDK и версионный API."""

from django.urls import include, path

from support.api.auth import LogoutView, YandexCallbackView, YandexLoginView
from support.api.intake import SiteApplicationsView
from support.webhooks.views import SafeWebhookEventView

urlpatterns = [
    # /health/ и /ready/ — без токена (ADR-0006).
    path("", include("asu_s_sdk.django.health.urls")),
    path("api/v1/", include(("project.api.v1.urls", "v1"), namespace="v1")),
    path("api/docs/", include("project.api.docs")),
    # Вход сотрудников через Яндекс ID (ADR-0002).
    path("auth/yandex/login/", YandexLoginView.as_view(), name="yandex-login"),
    path("auth/yandex/callback/", YandexCallbackView.as_view(), name="yandex-callback"),
    path("auth/logout/", LogoutView.as_view(), name="logout"),
    # Вебхуки SDK от других сервисов ASU, по внутреннему токену. Подписки SDK не подключены:
    # консоль ни на что не подписывает другие сервисы (ADR-0008).
    path("api/internal/v1/webhooks/events/", SafeWebhookEventView.as_view(), name="webhook-events"),
    # Заявки с сайта от сервера сайта по сервисному токену; отдельный префикс, чтобы ASU открывала
    # наружу только его (ADR-0014, ADR-0015).
    path("api/intake/v1/applications/", SiteApplicationsView.as_view(), name="site-applications"),
]
