"""Обработчики событий, которые слушает card-service."""
import logging

from sqlmodel import Session, select

from . import events
from .db import engine
from .models import Card, CardStatusHistory
from .services import create_card, latest_card, renew, reissue

log = logging.getLogger("handlers")
YEARS = 5


def on_application_approved(data: dict) -> None:
    """ApplicationApproved: выпускаем, продлеваем или перевыпускаем карту и сообщаем CardIssued."""
    application_id = data["application_id"]
    citizen_id = data["citizen_id"]
    kind = data.get("type", "issue")

    with Session(engine) as session:
        # повторное событие по тому же заявлению игнорируется
        if session.exec(select(Card).where(Card.application_id == application_id)).first():
            log.info("По заявлению %s карта уже есть, событие пропущено", application_id)
            return

        if kind == "issue":
            benefit_ids = data.get("benefit_ids") or []
            if not benefit_ids:
                log.warning("В событии по заявлению %s нет льгот, карта не выпущена", application_id)
                return
            card = create_card(session, citizen_id, application_id, benefit_ids, YEARS, None, "Карта выпущена")
            action = "issued"
        else:
            old = latest_card(session, citizen_id)
            if old is None:
                log.warning("У гражданина %s нет карты для операции «%s»", citizen_id, kind)
                return
            if kind == "renew":
                reason = f"Продлена по заявлению {application_id}"
                if session.exec(select(CardStatusHistory).where(CardStatusHistory.card_id == old.id,
                                                                CardStatusHistory.reason == reason)).first():
                    return  # это продление уже выполнено
                card = renew(session, old, YEARS, None, reason)
                action = "renewed"
            else:
                card = reissue(session, old, application_id, YEARS, None, f"Перевыпуск по заявлению {application_id}")
                action = "reissued"
        session.commit()
        result = {"application_id": application_id, "card_id": card.id, "card_number": card.card_number,
                  "action": action}
    events.publish("CardIssued", result)


HANDLERS = {"ApplicationApproved": on_application_approved}
