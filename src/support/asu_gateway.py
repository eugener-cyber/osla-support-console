"""Общая часть шлюзов к внутренним API сервисов ASU через коннекторы SDK (Core, CATALOG).

Обходит две особенности SDK 0.3.19: ``base_url`` коннектора читается из окружения при импорте
(берём его из настроек при вызове), а транспорт отдаёт 422 и 5xx как успешный ответ и повторяет
4xx (повторы отключены, код ответа проверяется здесь). Вопросы переданы ASU (письмо 21).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from time import monotonic
from typing import Any, ClassVar
from uuid import UUID

import httpx
from django.conf import settings


class ServiceUnavailable(RuntimeError):
    """Сервис ASU не ответил или ответил ошибкой: повторить позже."""


class ContractError(Exception):
    """Ответ сервиса не совпал с ожидаемой схемой; ``ValueError`` не наследуется намеренно:
    его ловят разборы UUID и дат, и ошибка контракта потерялась бы."""


class Fields:
    """Строгое чтение полей объекта ответа; ``where`` — путь для сообщения об ошибке."""

    def __init__(self, error: type[ContractError], raw: object, where: str) -> None:
        if not isinstance(raw, Mapping):
            raise error(f"{where}: ожидался объект")
        self.error, self.raw, self.where = error, raw, where

    def _get(self, name: str) -> object:
        if name not in self.raw:
            raise self.error(f"{self.where}.{name}: поле отсутствует")
        return self.raw[name]

    def text(self, name: str) -> str:
        value = self._get(name)
        if not isinstance(value, str):
            raise self.error(f"{self.where}.{name}: ожидалась строка")
        return value

    def optional_text(self, name: str) -> str | None:
        return None if self._get(name) is None else self.text(name)

    def flag(self, name: str) -> bool:
        value = self._get(name)
        if not isinstance(value, bool):
            raise self.error(f"{self.where}.{name}: ожидалось true/false")
        return value

    def uuid(self, name: str) -> UUID:
        try:
            return UUID(self.text(name))
        except ValueError:
            raise self.error(f"{self.where}.{name}: ожидался UUID") from None

    def optional_uuid(self, name: str) -> UUID | None:
        return None if self._get(name) is None else self.uuid(name)

    def moment(self, name: str) -> datetime:
        try:
            value = datetime.fromisoformat(self.text(name))
        except ValueError:
            raise self.error(f"{self.where}.{name}: ожидалась дата ISO 8601") from None
        if value.utcoffset() is None:
            raise self.error(f"{self.where}.{name}: дата без часового пояса")
        return value

    def items(self, name: str) -> list[object]:
        value = self._get(name)
        if not isinstance(value, list):
            raise self.error(f"{self.where}.{name}: ожидался список")
        return value


class AsuGateway:
    """База шлюза: ``service`` — имя в сообщениях, ``host_setting`` — настройка адреса.

    ``transport`` подменяет сеть в тестах (``httpx.MockTransport``); заголовки и запрос
    остаются настоящими — из SDK. ``deadline`` — момент ``monotonic()``, после которого сервис
    больше не вызываем: общий срок для нескольких вызовов шлюза.
    """

    service: ClassVar[str]
    host_setting: ClassVar[str]
    unavailable: ClassVar[type[ServiceUnavailable]] = ServiceUnavailable

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: int = 30,
        deadline: float | None = None,
    ) -> None:
        self._transport, self._timeout, self._deadline = transport, timeout, deadline

    def _connector(
        self, kind: Any, *, timeout: float | None = None, headers: Mapping[str, str] | None = None
    ) -> Any:
        limit = self._timeout if timeout is None else timeout
        if self._deadline is not None:
            left = self._deadline - monotonic()
            if left <= 0:
                raise self.unavailable(f"{self.service} отвечает слишком долго: срок вышел")
            limit = min(limit, left)
        connector = kind(max_retries=0, timeout=limit)
        options = connector.client_options  # тот же словарь использует транспорт SDK
        options["base_url"] = getattr(settings, self.host_setting)
        # SDK не умеет передать свой заголовок в get(): headers уходит в запрос дважды.
        options["headers"] = {**options["headers"], **(headers or {})}
        if self._transport is not None:
            options["transport"] = self._transport
        return connector

    def _call(self, connector: Any, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        """GET с проверкой кода ответа; 404 — ``None``. Повтор решает вызывающий."""
        response = self._request(lambda: connector.get(endpoint=endpoint, params=params), endpoint)
        if response.status_code == 404:
            return None
        self._check(response, endpoint)
        try:
            return response.json()
        except ValueError as exc:
            raise self.unavailable(f"{self.service} ответил не JSON: {endpoint}") from exc

    def _post(self, connector: Any, endpoint: str, body: dict[str, Any]) -> None:
        """POST с проверкой кода ответа; любой код от 400, включая 404, — ошибка."""
        self._check(
            self._request(lambda: connector.post(endpoint=endpoint, json=body), endpoint), endpoint
        )

    def _request(self, send: Any, endpoint: str) -> httpx.Response:
        try:
            response: httpx.Response = send()
        except httpx.HTTPStatusError as exc:
            response = exc.response
        except httpx.RequestError as exc:
            raise self.unavailable(f"{self.service} недоступен: {endpoint}") from exc
        return response

    def _check(self, response: httpx.Response, endpoint: str) -> None:
        if response.status_code >= 400:
            raise self.unavailable(f"{self.service} ответил {response.status_code}: {endpoint}")
