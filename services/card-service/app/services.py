import secrets
from datetime import date

from sqlmodel import Session, select

from .models import Card, CardBenefit, CardStatusHistory


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 февраля
        return d.replace(year=d.year + years, day=28)


def new_number(session: Session) -> str:
    while True:
        number = "".join(secrets.choice("0123456789") for _ in range(16))
        if session.exec(select(Card).where(Card.card_number == number)).first() is None:
            return number


def log_status(session: Session, card: Card, new_status: str, reason: str | None, user_id: int | None) -> None:
    card.status = new_status
    session.add(card)
    session.add(CardStatusHistory(card_id=card.id, status=new_status, reason=reason, changed_by=user_id))


def create_card(session: Session, citizen_id: int, application_id: int | None, benefit_ids: list[int],
                years: int, user_id: int | None, reason: str) -> Card:
    card = Card(citizen_id=citizen_id, application_id=application_id, card_number=new_number(session),
                valid_until=add_years(date.today(), years))
    session.add(card)
    session.flush()
    for benefit_id in sorted(set(benefit_ids)):
        session.add(CardBenefit(card_id=card.id, benefit_id=benefit_id))
    log_status(session, card, "active", reason, user_id)
    return card


def renew(session: Session, card: Card, years: int, user_id: int | None, reason: str) -> Card:
    card.valid_until = add_years(max(card.valid_until, date.today()), years)
    log_status(session, card, "active", reason, user_id)
    return card


def reissue(session: Session, old: Card, application_id: int | None, years: int, user_id: int | None,
            reason: str | None) -> Card:
    benefit_ids = [b.benefit_id for b in session.exec(select(CardBenefit).where(CardBenefit.card_id == old.id))]
    log_status(session, old, "replaced", reason or "Перевыпуск", user_id)
    return create_card(session, old.citizen_id, application_id, benefit_ids, years, user_id,
                       f"Выпущена взамен карты {old.card_number}")


def latest_card(session: Session, citizen_id: int) -> Card | None:
    """Последняя действующая или заблокированная карта гражданина (замененные не считаются)."""
    return session.exec(select(Card).where(Card.citizen_id == citizen_id, Card.status != "replaced")
                        .order_by(Card.id.desc())).first()
