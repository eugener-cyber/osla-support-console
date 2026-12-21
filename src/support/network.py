"""Вход сотрудников только из сети OSLA (#73, ADR-0002, раздел «Сеть»).

Сети — ``STAFF_NETWORKS``; пусто — проверка выключена. Адрес клиента — тот же, что у лимита
входа: ``get_ident`` DRF по ``NUM_PROXIES``. Неразбираемый адрес считается «вне сети».
"""

from __future__ import annotations

import ipaddress

from django.conf import settings
from django.http import HttpRequest
from rest_framework.throttling import BaseThrottle

# Флаг в сессии: отказ «не из сети» уже записан в журнал (одна запись на сессию).
DENIED_KEY = "support_network_denied"


def client_address(request: HttpRequest) -> str:
    return str(BaseThrottle().get_ident(request) or "")  # type: ignore[arg-type]


def inside(request: HttpRequest) -> bool:
    """Адрес клиента в одной из сетей OSLA; при пустом списке — всегда да."""
    networks = settings.STAFF_NETWORKS
    if not networks:
        return True
    try:
        address = ipaddress.ip_address(client_address(request).strip())
    except ValueError:
        return False
    return any(address in network for network in networks)
