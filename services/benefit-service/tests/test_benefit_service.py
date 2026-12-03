import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET"] = "test-secret"

import jwt
import pytest
from fastapi.testclient import TestClient

from app.main import app


def token(user_id: int, role: str) -> dict:
    t = jwt.encode({"sub": str(user_id), "role": role}, "test-secret", algorithm="HS256")
    return {"Authorization": f"Bearer {t}"}


ADMIN, EMPLOYEE, CITIZEN = token(1, "admin"), token(2, "employee"), token(3, "citizen")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_auth_required_and_seed_data(client):
    assert client.get("/categories").status_code in (401, 403)
    r = client.get("/categories", headers=CITIZEN)
    assert r.status_code == 200 and len(r.json()) >= 4
    assert client.get("/benefits", headers=CITIZEN).status_code == 200


def test_categories_crud_and_permissions(client):
    assert client.post("/categories", json={"name": "Тест"}, headers=CITIZEN).status_code == 403
    r = client.post("/categories", json={"name": "Тест"}, headers=EMPLOYEE)
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.post("/categories", json={"name": "Тест"}, headers=EMPLOYEE).status_code == 409
    r = client.patch(f"/categories/{cid}", json={"is_active": False}, headers=EMPLOYEE)
    assert r.json()["is_active"] is False
    assert client.get("/categories?active_only=true", headers=CITIZEN).json() \
        and all(c["is_active"] for c in client.get("/categories?active_only=true", headers=CITIZEN).json())
    assert client.patch("/categories/9999", json={"is_active": True}, headers=EMPLOYEE).status_code == 404


def test_benefits_rules_and_view(client):
    cid = client.post("/categories", json={"name": "Для льгот"}, headers=EMPLOYEE).json()["id"]
    bid = client.post("/benefits", json={"name": "Тест-льгота", "type": "discount"}, headers=ADMIN).json()["id"]
    assert client.post("/benefits", json={"name": "x", "type": "discount"}, headers=EMPLOYEE).status_code == 403

    bad = client.post(f"/categories/{cid}/benefits",
                      json={"benefit_id": bid, "valid_from": "2026-05-01", "valid_to": "2026-01-01"}, headers=ADMIN)
    assert bad.status_code == 400
    ok = client.post(f"/categories/{cid}/benefits", json={"benefit_id": bid, "valid_from": "2026-01-01"}, headers=ADMIN)
    assert ok.status_code == 201
    assert client.post(f"/categories/{cid}/benefits", json={"benefit_id": bid, "valid_from": "2026-01-01"},
                       headers=ADMIN).status_code == 409
    assert client.post(f"/categories/{cid}/rules", json={"min_age": 70, "max_age": 60}, headers=ADMIN).status_code == 400
    assert client.post(f"/categories/{cid}/rules", json={"required_doc_type": "passport", "min_age": 18},
                       headers=ADMIN).status_code == 201

    view = client.get(f"/categories/{cid}/benefits", headers=CITIZEN).json()
    assert view["category"]["name"] == "Для льгот"
    assert [b["name"] for b in view["benefits"]] == ["Тест-льгота"]
    assert view["rules"][0]["required_doc_type"] == "passport"


def test_verification_flow(client):
    cid = client.post("/categories", json={"name": "Для проверки"}, headers=EMPLOYEE).json()["id"]
    client.post(f"/categories/{cid}/rules", json={"required_doc_type": "passport", "min_age": 18}, headers=ADMIN)

    ok = client.post("/verifications", json={"application_id": 10, "citizen_id": 3, "category_id": cid,
                                             "birth_date": "1990-01-01", "document_types": ["passport"]},
                     headers=EMPLOYEE)
    assert ok.status_code == 201 and ok.json()["status"] == "passed"

    bad = client.post("/verifications", json={"application_id": 11, "citizen_id": 3, "category_id": cid,
                                              "birth_date": "2020-01-01", "document_types": []}, headers=EMPLOYEE)
    assert bad.json()["status"] == "failed"
    assert {r["check_type"] for r in bad.json()["results"] if not r["passed"]} == {"documents", "age"}

    assert client.post("/verifications", json={"application_id": 12, "citizen_id": 3, "category_id": cid,
                                               "birth_date": "1990-01-01"}, headers=CITIZEN).status_code == 403

    ext = client.post("/verifications/10/external-check", json={}, headers=EMPLOYEE)
    assert ext.status_code == 200 and ext.json()["external_requests"][0]["response_status"] == "confirmed"
    got = client.get("/verifications/10", headers=EMPLOYEE)
    assert got.status_code == 200 and got.json()["application_id"] == 10
    assert client.get("/verifications/999", headers=EMPLOYEE).status_code == 404
    assert client.get("/verifications/10", headers=CITIZEN).status_code == 403


# ---------- события ----------
from app import events, handlers


@pytest.fixture
def published(monkeypatch):
    sent = []
    monkeypatch.setattr(events, "publish", lambda event, data: sent.append((event, data)) or True)
    return sent


def test_application_submitted_event(client, published):
    cid = client.post("/categories", json={"name": "Для события"}, headers=EMPLOYEE).json()["id"]
    client.post(f"/categories/{cid}/rules", json={"required_doc_type": "passport", "min_age": 18}, headers=ADMIN)

    handlers.on_application_submitted({"application_id": 50, "citizen_id": 3, "category_id": cid,
                                       "birth_date": "1990-01-01", "document_types": ["passport"]})
    assert published[-1] == ("EligibilityChecked", {"application_id": 50, "passed": True, "comment": None})
    assert client.get("/verifications/50", headers=EMPLOYEE).json()["status"] == "passed"

    handlers.on_application_submitted({"application_id": 51, "citizen_id": 3, "category_id": cid,
                                       "birth_date": None, "document_types": []})
    event, data = published[-1]
    assert event == "EligibilityChecked" and data["passed"] is False
    assert "не предъявлен" in data["comment"] and "Дата рождения" in data["comment"]

    handlers.on_application_submitted({"application_id": 52, "citizen_id": 3, "category_id": 99999,
                                       "birth_date": None, "document_types": []})
    assert published[-1] == ("EligibilityChecked", {"application_id": 52, "passed": False,
                                                    "comment": "Категория не найдена"})
