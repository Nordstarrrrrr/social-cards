"""Обработчики событий, которые слушает benefit-service."""
import logging
from datetime import date

from sqlmodel import Session

from . import events
from .db import engine
from .models import Category
from .verification import run_verification

log = logging.getLogger("handlers")


def on_application_submitted(data: dict) -> None:
    """ApplicationSubmitted: проверяем право на льготу и отвечаем событием EligibilityChecked."""
    application_id = data["application_id"]
    with Session(engine) as session:
        category = session.get(Category, data["category_id"])
        if category is None:
            result = {"application_id": application_id, "passed": False, "comment": "Категория не найдена"}
        else:
            birth = date.fromisoformat(data["birth_date"]) if data.get("birth_date") else None
            req, checks = run_verification(session, application_id, data["citizen_id"], category,
                                           birth, data.get("document_types") or [])
            session.commit()
            failed = [details for _type, passed, details in checks if not passed]
            result = {"application_id": application_id, "passed": req.status == "passed",
                      "comment": "; ".join(failed) or None}
    events.publish("EligibilityChecked", result)


HANDLERS = {"ApplicationSubmitted": on_application_submitted}
