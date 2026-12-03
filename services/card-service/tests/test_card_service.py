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


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def issue(client, application_id=100):
    return client.post("/cards", json={"citizen_id": 3, "application_id": application_id,
                                       "benefit_ids": [1, 2]}, headers=EMPLOYEE)


def test_issue_and_view(client):
    assert client.post("/cards", json={"citizen_id": 3, "benefit_ids": [1]}, headers=CITIZEN).status_code == 403
    r = issue(client)
    assert r.status_code == 201
    card = r.json()
    assert card["status"] == "active" and card["benefit_ids"] == [1, 2] and len(card["card_number"]) == 16
    # повторное событие по тому же заявлению игнорируется
    assert issue(client).status_code == 409

    assert [c["id"] for c in client.get("/cards/my", headers=CITIZEN).json()] == [card["id"]]
    assert client.get(f"/cards/{card['id']}", headers=OTHER).status_code == 403
    assert client.get(f"/cards/{card['id']}", headers=EMPLOYEE).status_code == 200
    assert client.get("/cards/999", headers=EMPLOYEE).status_code == 404
    assert client.get("/cards?citizen_id=3", headers=EMPLOYEE).status_code == 200


def test_block_unblock(client):
    cid = issue(client, 101).json()["id"]
    assert client.post(f"/cards/{cid}/block", json={"reason": "потеряна"}, headers=OTHER).status_code == 403
    r = client.post(f"/cards/{cid}/block", json={"reason": "потеряна"}, headers=CITIZEN)
    assert r.json()["status"] == "blocked"
    assert client.post(f"/cards/{cid}/block", json={}, headers=CITIZEN).status_code == 409
    # разблокировать может только сотрудник
    assert client.post(f"/cards/{cid}/unblock", json={}, headers=CITIZEN).status_code == 403
    r = client.post(f"/cards/{cid}/unblock", json={"reason": "найдена"}, headers=EMPLOYEE)
    assert r.json()["status"] == "active"
    assert [h["status"] for h in r.json()["history"]] == ["active", "blocked", "active"]


def test_renew_and_reissue(client):
    first = issue(client, 102).json()
    renewed = client.post(f"/cards/{first['id']}/renew", json={"years": 2}, headers=EMPLOYEE).json()
    assert renewed["valid_until"] > first["valid_until"]

    new = client.post(f"/cards/{first['id']}/reissue", json={"reason": "износ"}, headers=EMPLOYEE)
    assert new.status_code == 201
    assert new.json()["card_number"] != first["card_number"] and new.json()["benefit_ids"] == [1, 2]
    old = client.get(f"/cards/{first['id']}", headers=EMPLOYEE).json()
    assert old["status"] == "replaced"
    assert client.post(f"/cards/{first['id']}/reissue", json={}, headers=EMPLOYEE).status_code == 409
    assert client.post(f"/cards/{first['id']}/renew", json={}, headers=EMPLOYEE).status_code == 409


# ---------- события ----------
from app import events, handlers

C30 = token(30, "citizen")


@pytest.fixture
def published(monkeypatch):
    sent = []
    monkeypatch.setattr(events, "publish", lambda event, data: sent.append((event, data)) or True)
    return sent


def approved(app_id, kind="issue", benefit_ids=(1, 2)):
    return {"application_id": app_id, "citizen_id": 30, "type": kind, "category_id": 1,
            "benefit_ids": list(benefit_ids)}


def test_card_lifecycle_by_events(client, published):
    # нет карты: продлевать и перевыпускать нечего
    handlers.on_application_approved(approved(300, "renew"))
    assert published == []

    handlers.on_application_approved(approved(301, "issue"))
    cards = client.get("/cards/my", headers=C30).json()
    assert len(cards) == 1 and cards[0]["benefit_ids"] == [1, 2] and cards[0]["application_id"] == 301
    assert published[-1][0] == "CardIssued" and published[-1][1]["action"] == "issued"

    handlers.on_application_approved(approved(301, "issue"))  # повтор игнорируется
    assert len(published) == 1 and len(client.get("/cards/my", headers=C30).json()) == 1

    handlers.on_application_approved(approved(302, "renew"))
    renewed = client.get("/cards/my", headers=C30).json()[0]
    assert renewed["valid_until"] > cards[0]["valid_until"] and published[-1][1]["action"] == "renewed"
    handlers.on_application_approved(approved(302, "renew"))  # то же продление дважды не делается
    assert client.get("/cards/my", headers=C30).json()[0]["valid_until"] == renewed["valid_until"]

    handlers.on_application_approved(approved(303, "reissue"))
    result = client.get("/cards/my", headers=C30).json()
    assert [c["status"] for c in result] == ["replaced", "active"]
    assert result[1]["benefit_ids"] == [1, 2] and published[-1][1]["action"] == "reissued"


def test_issue_without_benefits_is_skipped(client, published):
    event = {"application_id": 310, "citizen_id": 31, "type": "issue", "category_id": 1, "benefit_ids": []}
    handlers.on_application_approved(event)
    assert published == [] and client.get("/cards?citizen_id=31", headers=EMPLOYEE).json() == []
