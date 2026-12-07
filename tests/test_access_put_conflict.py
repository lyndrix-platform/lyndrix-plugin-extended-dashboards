"""``PUT /access`` shares the save response of the document API: a conflict
names the server's state, every issue carries a level, a save returns warnings."""

import pytest

from tests.conftest import HAVE_CORE
from tests.test_dashboards_api import api, error_of  # noqa: F401

pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")

TEXT = "permissions:\n  - {id: dash.example.view, label: Example view}\nroles: []\n"


def test_put_access_conflict_carries_current_and_levels(api):  # noqa: F811
    client = api.login("manager")
    saved = client.put("/access", json={"text": TEXT})
    assert saved.status_code == 200 and saved.json()["warnings"] == []
    stale = client.put("/access", json={"text": TEXT + "# x\n", "expected_revision": 0})
    assert stale.status_code == 409
    error = error_of(stale)
    assert error["current"] == {"revision": 1, "content_hash": saved.json()["content_hash"]}
    bad = client.put("/access", json={"text": "permissions: 5\n", "expected_revision": 1})
    assert {i["level"] for i in error_of(bad)["issues"]} == {"error"}
