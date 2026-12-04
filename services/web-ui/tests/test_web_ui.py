import httpx
import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def browser():
    with TestClient(main.app, follow_redirects=False) as client:
        yield client


@pytest.mark.parametrize(
    ("role", "page"),
    [
        ("citizen", "/cards"),
        ("employee", "/staff/applications"),
        ("admin", "/admin/users"),
    ],
    ids=["citizen", "employee", "admin"],
)
def test_positive_login_opens_role_page(browser, monkeypatch, check_case, role, page):
    def fake_login(url, *, json, **kwargs):
        assert url.endswith("/auth/login")
        assert json == {"email": "demo@example.com", "password": "DemoPass123"}
        return httpx.Response(200, json={"access_token": "test-token"})

    def fake_profile(url, *, headers, **kwargs):
        assert url.endswith("/users/me")
        assert headers["Authorization"] == "Bearer test-token"
        return httpx.Response(200, json={"role": role})

    monkeypatch.setattr(main.httpx, "post", fake_login)
    monkeypatch.setattr(main.httpx, "get", fake_profile)

    response = browser.post(
        "/login", data={"email": "demo@example.com", "password": "DemoPass123"}
    )
    check_case(response, role=role, status=303, location=page, session=True)


def test_positive_citizen_sees_own_card(browser, monkeypatch, check_case):
    def fake_cards(url, *, headers, **kwargs):
        assert url == f"{main.CARD_API}/cards/my"
        assert headers["Authorization"] == "Bearer citizen-token"
        return httpx.Response(200, json=[{
            "id": 7, "card_number": "TEST-007", "status": "active",
            "valid_until": "2031-12-04", "application_id": 3,
        }])

    monkeypatch.setattr(main, "api", lambda *args: {"role": "citizen"})
    monkeypatch.setattr(main.httpx, "get", fake_cards)
    browser.cookies.set(main.COOKIE_NAME, "citizen-token")

    response = browser.get("/cards")
    check_case(response, role="citizen", status=200, text=("TEST-007", "Заявление № 3"))


def test_positive_employee_sees_review_queue(browser, monkeypatch, check_case):
    def fake_queue(url, *, params, headers, **kwargs):
        assert url == f"{main.APPLICATION_API}/applications"
        assert params == {"status_filter": "on_review"}
        assert headers["Authorization"] == "Bearer employee-token"
        return httpx.Response(200, json=[{
            "id": 3, "citizen_id": 7, "category_id": 1,
            "type": "issue", "status": "on_review", "documents": [],
        }])

    monkeypatch.setattr(main, "api", lambda *args: {"role": "employee"})
    monkeypatch.setattr(main.httpx, "get", fake_queue)
    browser.cookies.set(main.COOKIE_NAME, "employee-token")

    response = browser.get("/staff/applications")
    check_case(response, role="employee", status=200, text=("Одобрить заявление № 3",))


def test_positive_admin_sees_users(browser, monkeypatch, check_case):
    def fake_users(url, *, headers, **kwargs):
        assert url == f"{main.USER_API}/users"
        assert headers["Authorization"] == "Bearer admin-token"
        return httpx.Response(200, json=[{
            "id": 7, "email": "citizen@example.com",
            "role": "citizen", "status": "active",
        }])

    monkeypatch.setattr(main.httpx, "get", fake_users)
    browser.cookies.set(main.COOKIE_NAME, "admin-token")

    response = browser.get("/admin/users")
    check_case(
        response, role="admin", status=200,
        text=("citizen@example.com", "/admin/users/7/role"),
    )


def test_negative_login_rejects_wrong_password(browser, monkeypatch, check_case):
    def fake_login(url, *, json, **kwargs):
        assert url.endswith("/auth/login")
        assert json["password"] == "wrong"
        return httpx.Response(401, json={"detail": "Неверный пароль"})

    monkeypatch.setattr(main.httpx, "post", fake_login)

    response = browser.post(
        "/login", data={"email": "demo@example.com", "password": "wrong"}
    )
    check_case(response, status=401, text=("Проверь данные для входа",), session=False)


def test_negative_citizen_cannot_open_admin_page(browser, monkeypatch, check_case):
    def fake_users(url, *, headers, **kwargs):
        assert url.endswith("/users")
        assert headers["Authorization"] == "Bearer citizen-token"
        return httpx.Response(403, json={"detail": "Нужна роль администратора"})

    monkeypatch.setattr(main.httpx, "get", fake_users)
    browser.cookies.set(main.COOKIE_NAME, "citizen-token")

    response = browser.get("/admin/users")
    check_case(
        response, role="citizen", status=403,
        text=("Раздел доступен только администратору",),
    )


def test_negative_guest_redirected_from_admin(browser, check_case):
    response = browser.get("/admin/users")
    check_case(response, role="guest", status=303, location="/", session=False)


def test_negative_citizen_cannot_see_staff_queue(browser, monkeypatch, check_case):
    monkeypatch.setattr(main, "api", lambda *args: {"role": "citizen"})
    browser.cookies.set(main.COOKIE_NAME, "citizen-token")

    response = browser.get("/staff/applications")
    check_case(response, role="citizen", status=403, text=("Этот раздел недоступен твоей роли",))


def test_negative_login_requires_password(browser, check_case):
    response = browser.post("/login", data={"email": "demo@example.com"})
    check_case(response, status=422, missing_field="password", session=False)


def test_negative_login_when_user_service_unavailable(browser, monkeypatch, check_case):
    def fake_unavailable(url, **kwargs):
        assert url.endswith("/auth/login")
        raise httpx.ConnectError("Test connection failure")

    monkeypatch.setattr(main.httpx, "post", fake_unavailable)

    response = browser.post(
        "/login", data={"email": "demo@example.com", "password": "DemoPass123"}
    )
    check_case(response, status=503, text=("Сервис пользователей недоступен",), session=False)