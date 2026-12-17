"""Доменное приложение консоли поддержки."""

from django.apps import AppConfig


class SupportConfig(AppConfig):
    name = "support"
    verbose_name = "Консоль поддержки"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # Регистрация обработчиков в реестре вебхуков SDK.
        from support.webhooks import handlers  # noqa: F401
