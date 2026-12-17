"""Шлюз к внутреннему API ASU-S-NOTIFICATIONS: уведомление в приложении и письмо."""

from __future__ import annotations

from dataclasses import asdict
from uuid import UUID

from asu_s_sdk.connectors.asu_s.notifications import (
    AsuNotificationData,
    AsuNotificationEmailData,
    AsuNotificationsConnector,
)
from asu_s_sdk.utils.json import to_json_safe

from support.asu_gateway import AsuGateway, ServiceUnavailable

IN_APP = "/api/internal/v1/notifications/"
EMAIL = "/api/internal/v1/emails/"


class NotificationsUnavailable(ServiceUnavailable):
    """NOTIFICATIONS не принял уведомление: повторить позже."""


class NotificationsGateway(AsuGateway):
    """Отправка уведомлений. Тела — датаклассы SDK, адреса — его же эндпоинты."""

    service = "NOTIFICATIONS"
    host_setting = "ASU_S_NOTIFICATIONS_HOST"
    unavailable = NotificationsUnavailable

    def in_app(self, recipient_id: UUID, title: str, message: str, data: dict[str, str]) -> None:
        body = AsuNotificationData(
            recipient_id=str(recipient_id), title=title, message=message, data=data
        )
        c = self._connector(AsuNotificationsConnector)
        self._post(c, IN_APP, to_json_safe(asdict(body)))

    def email(self, address: str, title: str, message: str) -> None:
        body = AsuNotificationEmailData(email=address, title=title, message=message)
        c = self._connector(AsuNotificationsConnector)
        self._post(c, EMAIL, to_json_safe(asdict(body)))
