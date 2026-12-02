"""Health endpoint is real and green."""

from pathlib import Path
import tomllib


def test_health_ok(client):
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["service"] == "heliotrope-backend"


def test_openapi_version_matches_package(client):
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as project_file:
        expected = tomllib.load(project_file)["project"]["version"]
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["version"] == expected
