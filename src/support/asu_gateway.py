"""Общая часть шлюзов к внутренним API сервисов ASU через коннекторы SDK (Core, CATALOG).

Обходит две особенности SDK 0.3.19: ``base_url`` коннектора читается из окружения при импорте
(берём его из настроек при вызове), а транспорт отдаёт 422 и 5xx как успешный ответ и повторяет
4xx (повторы отключены, код ответа проверяется здесь). Вопросы переданы ASU (письмо 21).
"""

from __future__ import annotations

from typing import Any, ClassVar

import httpx
from django.conf import settings


class ServiceUnavailable(RuntimeError):
    """Сервис ASU не ответил или ответил ошибкой: повторить позже."""


class AsuGateway:
    """База шлюза: ``service`` — имя в сообщениях, ``host_setting`` — настройка адреса.

    ``transport`` подменяет сеть в тестах (``httpx.MockTransport``); заголовки и запрос
    остаются настоящими — из SDK.
    """

    service: ClassVar[str]
    host_setting: ClassVar[str]
    unavailable: ClassVar[type[ServiceUnavailable]] = ServiceUnavailable

    def __init__(self, *, transport: httpx.BaseTransport | None = None, timeout: int = 30) -> None:
        self._transport, self._timeout = transport, timeout

    def _connector(self, kind: Any, **headers: str) -> Any:
        connector = kind(max_retries=0, timeout=self._timeout)
        options = connector.client_options  # тот же словарь использует транспорт SDK
        options["base_url"] = getattr(settings, self.host_setting)
        # SDK не умеет передать свой заголовок в get(): headers уходит в запрос дважды.
        options["headers"] = {**options["headers"], **headers}
        if self._transport is not None:
            options["transport"] = self._transport
        return connector

    def _call(self, connector: Any, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        """GET с проверкой кода ответа; 404 — ``None``. Повтор решает вызывающий."""
        try:
            response = connector.get(endpoint=endpoint, params=params)
        except httpx.HTTPStatusError as exc:
            response = exc.response
        except httpx.RequestError as exc:
            raise self.unavailable(f"{self.service} недоступен: {endpoint}") from exc
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise self.unavailable(f"{self.service} ответил {response.status_code}: {endpoint}")
        try:
            return response.json()
        except ValueError as exc:
            raise self.unavailable(f"{self.service} ответил не JSON: {endpoint}") from exc
