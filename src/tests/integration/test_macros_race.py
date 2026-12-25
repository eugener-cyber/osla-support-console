"""Две одновременные правки макроса: вторая не затирает первую (#331).

Отдельный модуль без ``pytestmark``: тестам с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

from support.models import Macro, MacroVersion
from support.services.visibility import StaffRole
from tests.integration.test_applications_service import staff
from tests.integration.test_macros import act, make
from tests.integration.test_staffing_race import _queued


def test_second_edit_gets_409(restore_truncate_guard: None, allow_test_flush: None) -> None:
    author, lead = staff(), staff(StaffRole.LEAD)
    macro = make(author)
    codes: list[int] = []

    outcome = _queued(
        "SELECT id FROM support_macro WHERE id = %s FOR UPDATE", [macro["id"]],
        lambda: codes.append(act(author, "edit", macro, text="Первая").status_code),
        lambda: codes.append(act(lead, "edit", macro, text="Вторая").status_code),
    )  # fmt: skip

    assert outcome == ("ok", "ok") and codes == [200, 409]
    assert Macro.objects.get().text == "Первая"
    assert MacroVersion.objects.count() == 2
