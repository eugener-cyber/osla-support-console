"""SDK ASU подключён в зафиксированной версии (ADR-0006)."""

from importlib.metadata import version

EXPECTED_SDK_VERSION = "0.3.19"


def test_sdk_version_is_pinned() -> None:
    # Версия меняется только отдельным PR вместе с этой константой.
    assert version("asu-s-sdk") == EXPECTED_SDK_VERSION


def test_sdk_is_importable() -> None:
    from asu_s_sdk.utils.exceptions.service import ServiceException

    assert issubclass(ServiceException, Exception)
