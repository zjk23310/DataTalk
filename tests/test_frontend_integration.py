from fastapi.testclient import TestClient

from datatalk.app import app


def test_root_route_returns_200_and_does_not_shadow_docs_or_api():
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        docs = client.get("/docs")
        assert docs.status_code == 200


def test_cors_preflight_allows_local_vite_dev_origin():
    with TestClient(app) as client:
        resp = client.options(
            "/api/questions",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
