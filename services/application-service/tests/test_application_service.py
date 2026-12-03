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


CITIZEN, OTHER, EMPLOYEE = token(3, "citizen"), token(4, "citizen"), token(2, "employee")
BODY = {"type": "issue", "category_id": 1,
        "documents": [{"doc_type": "pension_certificate", "file_ref": "scan1.pdf"}]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_submit_and_view(client):
    assert client.post("/applications", json=BODY, headers=EMPLOYEE).status_code == 403
    assert client.post("/applications", json={**BODY, "documents": []}, headers=CITIZEN).status_code == 422
    r = client.post("/applications", json=BODY, headers=CITIZEN)
    assert r.status_code == 201
    app_id = r.json()["id"]
    assert r.json()["status"] == "checking"
    assert [h["status"] for h in r.json()["history"]] == ["new", "checking"]

    mine = client.get("/applications/my", headers=CITIZEN).json()
    assert [a["id"] for a in mine] == [app_id]
    assert client.get("/applications/my", headers=OTHER).json() == []
    assert client.get(f"/applications/{app_id}", headers=OTHER).status_code == 403
    assert client.get(f"/applications/{app_id}", headers=EMPLOYEE).status_code == 200
    assert client.get("/applications/999", headers=CITIZEN).status_code == 404
    assert client.get("/applications", headers=CITIZEN).status_code == 403


def test_full_approval_flow(client):
    app_id = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    # решение до проверки права невозможно
    assert client.post(f"/applications/{app_id}/decision", json={"approved": True}, headers=EMPLOYEE).status_code == 409

    r = client.post(f"/applications/{app_id}/verification-result", json={"passed": True}, headers=EMPLOYEE)
    assert r.json()["status"] == "on_review"

    # отклонение без причины запрещено
    assert client.post(f"/applications/{app_id}/decision", json={"approved": False}, headers=EMPLOYEE).status_code == 400
    r = client.post(f"/applications/{app_id}/decision", json={"approved": True, "comment": "ок"}, headers=EMPLOYEE)
    assert r.json()["status"] == "approved" and r.json()["reviewer_id"] == 2

    r = client.post(f"/applications/{app_id}/complete", headers=EMPLOYEE)
    assert r.json()["status"] == "completed"
    assert [h["status"] for h in r.json()["history"]] == ["new", "checking", "on_review", "approved", "completed"]

    queue = client.get("/applications?status_filter=completed", headers=EMPLOYEE).json()
    assert app_id in [a["id"] for a in queue]


def test_failed_verification_rejects(client):
    app_id = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    r = client.post(f"/applications/{app_id}/verification-result",
                    json={"passed": False, "comment": "нет документа"}, headers=EMPLOYEE)
    assert r.json()["status"] == "rejected" and r.json()["decision_comment"] == "нет документа"
    assert client.post(f"/applications/{app_id}/complete", headers=EMPLOYEE).status_code == 409


# ---------- события ----------
from app import events, handlers, routes
from app.clients import ServiceUnavailable


@pytest.fixture
def published(monkeypatch):
    sent = []
    monkeypatch.setattr(events, "publish", lambda event, data: sent.append((event, data)) or True)
    return sent


def test_submit_publishes_event(client, published):
    r = client.post("/applications", json=BODY, headers=CITIZEN)
    assert published == [("ApplicationSubmitted", {
        "application_id": r.json()["id"], "citizen_id": 3, "type": "issue", "category_id": 1,
        "birth_date": None, "document_types": ["pension_certificate"]})]


def test_eligibility_event_updates_status(client, published):
    app_id = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    handlers.on_eligibility_checked({"application_id": app_id, "passed": True, "comment": None})
    got = client.get(f"/applications/{app_id}", headers=CITIZEN).json()
    assert got["status"] == "on_review" and got["history"][-1]["changed_by"] == 0
    # повторное событие ничего не меняет
    handlers.on_eligibility_checked({"application_id": app_id, "passed": False, "comment": "x"})
    assert client.get(f"/applications/{app_id}", headers=CITIZEN).json()["status"] == "on_review"

    other = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    handlers.on_eligibility_checked({"application_id": other, "passed": False, "comment": "нет документа"})
    got = client.get(f"/applications/{other}", headers=CITIZEN).json()
    assert got["status"] == "rejected" and got["decision_comment"] == "нет документа"
    handlers.on_eligibility_checked({"application_id": 99999, "passed": True, "comment": None})  # не падает


def test_decision_publishes_approved_and_card_issued_completes(client, published, monkeypatch):
    monkeypatch.setattr(routes, "get_benefit_ids", lambda category_id, auth: [1, 2])
    app_id = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    handlers.on_eligibility_checked({"application_id": app_id, "passed": True, "comment": None})
    assert client.post(f"/applications/{app_id}/decision", json={"approved": True}, headers=EMPLOYEE).status_code == 200
    assert published[-1] == ("ApplicationApproved", {"application_id": app_id, "citizen_id": 3, "type": "issue",
                                                     "category_id": 1, "benefit_ids": [1, 2]})
    handlers.on_card_issued({"application_id": app_id, "card_id": 1, "card_number": "1", "action": "issued"})
    assert client.get(f"/applications/{app_id}", headers=CITIZEN).json()["status"] == "completed"


def test_rejection_does_not_publish_and_benefit_service_down(client, published, monkeypatch):
    app_id = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    handlers.on_eligibility_checked({"application_id": app_id, "passed": True, "comment": None})
    count = len(published)
    client.post(f"/applications/{app_id}/decision", json={"approved": False, "comment": "нет"}, headers=EMPLOYEE)
    assert len(published) == count  # при отказе карта не нужна

    other = client.post("/applications", json=BODY, headers=CITIZEN).json()["id"]
    handlers.on_eligibility_checked({"application_id": other, "passed": True, "comment": None})

    def down(category_id, auth):
        raise ServiceUnavailable("benefit-service")
    monkeypatch.setattr(routes, "get_benefit_ids", down)
    assert client.post(f"/applications/{other}/decision", json={"approved": True}, headers=EMPLOYEE).status_code == 503
    assert client.get(f"/applications/{other}", headers=CITIZEN).json()["status"] == "on_review"
