"""POST /volumes/ while projects are hidden: what a refused default project answers.

While projects are hidden, a volume that names neither a project nor a
parent volume goes into the unit's default project
(app.core.unit_mode.default_project), made when the unit has none. When
that project cannot be had, the volume is not created: the project lock
not taken is a 503 with the lock's message, a project directory that is
another project's (also when the list import raises it) is a 409
`project_directory_taken`, and a list refused otherwise is a 409 with its
message.

The volumes are built as test_volume_change_log.py builds them.

    python -m pytest tests/unit/test_volume_default_project_refusals.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_unit_mode import _unit
from tests.unit.test_volume_change_log import operator  # noqa: F401  (fixture)


def _refusal(name):
    from app.core import list_import, list_import_checks
    from app.core.project_names import ProjectDirectoryTaken
    return {
        "lock": list_import.ProjectLockUnavailable(list_import.PROJECT_LOCK_UNAVAILABLE_MESSAGE),
        "directory": ProjectDirectoryTaken(),
        "list_directory": list_import.ListProjectDirectoryTaken(),
        "list": list_import_checks.ListRefused("'default' is a volume's stem directory"),
    }[name]


def _answer(name):
    from app.core import list_import
    from app.core.project_names import PROJECT_DIRECTORY_TAKEN, PROJECT_DIRECTORY_TAKEN_MESSAGE
    taken = (409, {"code": PROJECT_DIRECTORY_TAKEN, "message": PROJECT_DIRECTORY_TAKEN_MESSAGE})
    return {
        "lock": (503, list_import.PROJECT_LOCK_UNAVAILABLE_MESSAGE),
        "directory": taken,
        "list_directory": taken,
        "list": (409, {"message": "'default' is a volume's stem directory"}),
    }[name]


@pytest.mark.unit
@pytest.mark.parametrize("name", ["lock", "directory", "list_directory", "list"])
def test_a_default_project_that_cannot_be_had_creates_no_volume(operator, db_session, monkeypatch, name):
    from app.core import unit_mode
    from app.models.volume import Volume
    from app.models.project import Project
    _unit(db_session, "backup", projects_enabled=False)
    asked = []

    def refused(db, actor):
        asked.append(actor)
        raise _refusal(name)

    monkeypatch.setattr(unit_mode, "default_project", refused)

    resp = operator.post("/volumes/", json={"name": "N", "filename_stem": "xx-new-1"})

    status, detail = _answer(name)
    assert resp.status_code == status, resp.text
    assert resp.json()["detail"] == detail
    assert asked == ["op"]
    db_session.expire_all()
    assert db_session.query(Volume).count() == 0
    assert db_session.query(Project).count() == 0
