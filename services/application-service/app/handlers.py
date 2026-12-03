"""Обработчики событий, которые слушает application-service."""
import logging

from sqlmodel import Session

from .db import engine
from .models import Application
from .services import SYSTEM_USER_ID, apply_verification_result, set_status

log = logging.getLogger("handlers")


def on_eligibility_checked(data: dict) -> None:
    """EligibilityChecked: benefit-service закончил проверку права на льготу."""
    with Session(engine) as session:
        app_obj = session.get(Application, data["application_id"])
        if app_obj is None:
            log.warning("Заявление %s не найдено", data["application_id"])
            return
        if not apply_verification_result(session, app_obj, bool(data["passed"]),
                                         data.get("comment"), SYSTEM_USER_ID):
            log.info("Заявление %s не на проверке, событие пропущено", app_obj.id)
            return
        session.commit()


def on_card_issued(data: dict) -> None:
    """CardIssued: card-service выпустил (продлил, перевыпустил) карту."""
    with Session(engine) as session:
        app_obj = session.get(Application, data["application_id"])
        if app_obj is None or app_obj.status != "approved":
            log.info("Событие CardIssued пропущено (заявление не найдено или не одобрено)")
            return
        set_status(session, app_obj, "completed", SYSTEM_USER_ID)
        session.commit()


HANDLERS = {
    "EligibilityChecked": on_eligibility_checked,
    "CardIssued": on_card_issued,
}
