"""Шлюз к внутреннему API ASU-S-NOTIFICATIONS: уведомление в приложении и письмо."""

from __future__ import annotations

from dataclasses import asdict
from typing import Final
from uuid import UUID

import httpx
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


class NotificationsRejected(Exception):
    """NOTIFICATIONS отклонил запрос насовсем (4xx, кроме 408 и 429): повтор не поможет."""


# Коды, при которых повтор может помочь.
TRANSIENT: Final = frozenset({408, 429})


class NotificationsGateway(AsuGateway):
    """Отправка уведомлений. Тела — датаклассы SDK, адреса — его же эндпоинты."""

    service = "NOTIFICATIONS"
    host_setting = "ASU_S_NOTIFICATIONS_HOST"
    unavailable = NotificationsUnavailable

    def _check(self, response: httpx.Response, endpoint: str) -> None:
        code = response.status_code
        if 400 <= code < 500 and code not in TRANSIENT:
            raise NotificationsRejected(f"{self.service} ответил {code}: {endpoint}")
        super()._check(response, endpoint)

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
