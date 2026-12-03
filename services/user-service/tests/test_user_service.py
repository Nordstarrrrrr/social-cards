import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "admin12345"

import pytest
from fastapi.testclient import TestClient

from app.main import app

CITIZEN = {
    "email": "ivan@example.com", "phone": "+79990000000", "password": "secret123",
    "last_name": "Иванов", "first_name": "Иван", "middle_name": "Иванович",
    "birth_date": "1960-05-17", "snils": "123-456-789 01", "address": "г. Уфа, ул. Ленина, 1",
}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def login(client, email, password):
    return client.post("/auth/login", json={"email": email, "password": password})


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_register_login_me(client):
    r = client.post("/auth/register", json=CITIZEN)
    assert r.status_code == 201
    assert r.json()["role"] == "citizen"
    assert r.json()["citizen"]["snils"] == "12345678901"

    # повторная регистрация с тем же email
    assert client.post("/auth/register", json=CITIZEN).status_code == 409

    tokens = login(client, CITIZEN["email"], CITIZEN["password"]).json()
    me = client.get("/users/me", headers=auth(tokens["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == CITIZEN["email"]


def test_wrong_password_and_validation(client):
    assert login(client, CITIZEN["email"], "wrong-password").status_code == 401
    bad = {**CITIZEN, "email": "x@example.com", "snils": "123"}
    assert client.post("/auth/register", json=bad).status_code == 422


def test_refresh_rotates_token(client):
    tokens = login(client, CITIZEN["email"], CITIZEN["password"]).json()
    r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    # старый refresh-токен уже не работает
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_admin_manages_users(client):
    admin = login(client, "admin@example.com", "admin12345").json()
    headers = auth(admin["access_token"])

    users = client.get("/users", headers=headers)
    assert users.status_code == 200
    citizen = next(u for u in users.json() if u["email"] == CITIZEN["email"])

    # гражданин не может смотреть список пользователей
    citizen_tokens = login(client, CITIZEN["email"], CITIZEN["password"]).json()
    assert client.get("/users", headers=auth(citizen_tokens["access_token"])).status_code == 403

    # блокировка: вход запрещён, refresh-токены отозваны
    r = client.patch(f"/users/{citizen['id']}", json={"status": "blocked"}, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "blocked"
    assert login(client, CITIZEN["email"], CITIZEN["password"]).status_code == 403
    assert client.post("/auth/refresh", json={"refresh_token": citizen_tokens["refresh_token"]}).status_code == 401

    # смена роли
    r = client.patch(f"/users/{citizen['id']}", json={"status": "active", "role": "employee"}, headers=headers)
    assert r.json()["role"] == "employee"

    # неизвестный пользователь и изменение самого себя
    assert client.patch("/users/9999", json={"status": "blocked"}, headers=headers).status_code == 404
    admin_id = next(u["id"] for u in users.json() if u["email"] == "admin@example.com")
    assert client.patch(f"/users/{admin_id}", json={"status": "blocked"}, headers=headers).status_code == 400
