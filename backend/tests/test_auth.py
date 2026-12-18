from tests.conftest import login


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"
    ready = client.get("/api/v1/health/ready").json()
    assert ready["checks"]["database"] == "ok"
    assert ready["checks"]["postgis"] != "missing"


def test_login_success_and_me(client):
    headers = login(client)
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["user"]["email"] == "admin@sentinel.demo"
    assert me["organization"]["role"] == "ADMIN"
    assert "admin:users" in me["permissions"]


def test_login_wrong_password(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@sentinel.demo", "password": "wrong-password"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_credentials"


def test_unauthenticated_rejected(client):
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_invalid_token(client):
    r = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401


def test_register_creates_admin_of_new_workspace(client):
    r = client.post("/api/v1/auth/register", json={"email": "new@example.org", "full_name": "New Person", "password": "a-long-password-1"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["organization"]["role"] == "ADMIN"
    assert body["organization"]["organization_slug"] != "demo-public-health-lab"
    dup = client.post("/api/v1/auth/register", json={"email": "new@example.org", "full_name": "New Person", "password": "a-long-password-1"})
    assert dup.status_code == 409


def test_register_validates_password_length(client):
    r = client.post("/api/v1/auth/register", json={"email": "x@example.org", "full_name": "X Y", "password": "short"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_rbac_viewer_cannot_manage_users(client, viewer_headers, admin_headers):
    assert client.get("/api/v1/users", headers=viewer_headers).status_code == 403
    assert client.get("/api/v1/users", headers=admin_headers).status_code == 200


def test_admin_adds_member_and_changes_role(client, admin_headers):
    r = client.post("/api/v1/users", headers=admin_headers, json={"email": "rev2@example.org", "full_name": "Second Reviewer", "role": "REVIEWER", "password": "another-long-pass"})
    assert r.status_code == 201, r.text
    member_id = r.json()["id"]
    r = client.patch(f"/api/v1/users/{member_id}", headers=admin_headers, json={"role": "VIEWER"})
    assert r.json()["role"] == "VIEWER"
    audit = client.get("/api/v1/admin/audit", headers=admin_headers).json()
    assert any(a["action"] == "member.add" for a in audit["items"])


def test_organization_isolation(client, admin_headers):
    other = client.post("/api/v1/auth/register", json={"email": "iso@example.org", "full_name": "Iso Lated", "password": "a-long-password-1"}).json()
    h = {"Authorization": f"Bearer {other['access_token']}"}
    members = client.get("/api/v1/users", headers=h).json()
    assert [m["email"] for m in members] == ["iso@example.org"]


def test_runtime_config_hides_secrets(client, admin_headers):
    cfg = client.get("/api/v1/admin/config", headers=admin_headers).json()
    assert "gemini_api_key" not in cfg and "gemini_key_configured" in cfg


def test_production_rejects_development_secrets():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret="dev-only-insecure-jwt-secret-change-me-in-env", demo_password="x" * 12)
    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret="replace-with-a-long-random-secret-at-least-32-chars")
    ok = Settings(environment="production", jwt_secret="a-real-private-secret-of-enough-length-123")
    assert ok.environment == "production"
