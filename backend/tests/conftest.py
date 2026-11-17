from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from skillgap.api.auth import require_admin, require_user
from skillgap.api.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[require_user] = lambda: "synthetic-user"
    app.dependency_overrides[require_admin] = lambda: "synthetic-admin"
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(require_user, None)
