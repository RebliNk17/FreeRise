from freerise.api import routes_auth
from freerise.api.routes_transactions import _cell


def test_unknown_username_takes_the_same_password_check(client, user, monkeypatch):
    seen = []
    real = routes_auth.verify_login
    monkeypatch.setattr(
        routes_auth, "verify_login", lambda u, p: seen.append(u is None) or real(u, p)
    )
    for name in ("nobody", user["username"]):
        r = client.post("/api/auth/login", json={"username": name, "password": "wrong"})
        assert r.status_code == 401
    assert seen == [True, False]


def test_oversized_login_is_refused(client):
    body = {"username": "a" * 5000, "password": "b"}
    assert client.post("/api/auth/login", json=body).status_code == 422
    body = {"username": "a", "password": "b" * 5000}
    assert client.post("/api/auth/login", json=body).status_code == 422


def test_export_cells_never_run_as_formulas():
    assert _cell('=HYPERLINK("http://x")') == '\'=HYPERLINK("http://x")'
    assert _cell(" @SUM(1)")[0] == "'"
    assert _cell("שופרסל") == "שופרסל" and _cell("") == ""
