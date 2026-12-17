# asu-s-sdk 0.3.19: asu_s_sdk/utils/exceptions/service.py
from django_stubs_ext import StrPromise

class ServiceException(Exception):
    message: str | StrPromise | None
    code: int

    def __init__(self, message: str | StrPromise | None = None, code: int = 500) -> None: ...
