from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from .auth import STAFF, Principal, get_principal, require_roles
from .db import get_session
from .models import Card, CardBenefit, CardStatusHistory
from .services import create_card, log_status, renew, reissue
from .schemas import (CardOut, HistoryOut, IssueIn, ReasonIn, ReissueIn,
                      RenewIn)

router = APIRouter(tags=["cards"])
staff_only = Depends(require_roles(*STAFF))


def _out(session: Session, card: Card) -> CardOut:
    benefits = session.exec(select(CardBenefit).where(CardBenefit.card_id == card.id)
                            .order_by(CardBenefit.benefit_id)).all()
    history = session.exec(select(CardStatusHistory).where(CardStatusHistory.card_id == card.id)
                           .order_by(CardStatusHistory.id)).all()
    return CardOut(
        id=card.id, citizen_id=card.citizen_id, application_id=card.application_id,
        card_number=card.card_number, status=card.status, issued_at=card.issued_at,
        valid_until=card.valid_until, benefit_ids=[b.benefit_id for b in benefits],
        history=[HistoryOut.model_validate(h) for h in history],
    )


def _get(session: Session, card_id: int) -> Card:
    card = session.get(Card, card_id)
    if card is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Карта не найдена")
    return card


def _check_access(card: Card, principal: Principal) -> None:
    if not principal.is_staff and card.citizen_id != principal.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Это чужая карта")


# UC4.1 Выпустить карту (пока вручную сотрудником; потом по событию ApplicationApproved)
@router.post("/cards", response_model=CardOut, status_code=201)
def issue_card(data: IssueIn, principal: Principal = Depends(require_roles(*STAFF)),
               session: Session = Depends(get_session)):
    if data.application_id is not None and session.exec(
            select(Card).where(Card.application_id == data.application_id)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "По этому заявлению карта уже выпущена")
    card = create_card(session, data.citizen_id, data.application_id, data.benefit_ids,
                        data.valid_years, principal.user_id, "Карта выпущена")
    session.commit()
    session.refresh(card)
    return _out(session, card)


@router.get("/cards/my", response_model=list[CardOut])
def my_cards(principal: Principal = Depends(get_principal), session: Session = Depends(get_session)):
    cards = session.exec(select(Card).where(Card.citizen_id == principal.user_id).order_by(Card.id)).all()
    return [_out(session, c) for c in cards]


@router.get("/cards", response_model=list[CardOut], dependencies=[staff_only])
def list_cards(citizen_id: int | None = None, session: Session = Depends(get_session)):
    query = select(Card).order_by(Card.id)
    if citizen_id is not None:
        query = query.where(Card.citizen_id == citizen_id)
    return [_out(session, c) for c in session.exec(query)]


@router.get("/cards/{card_id}", response_model=CardOut)
def get_card(card_id: int, principal: Principal = Depends(get_principal),
             session: Session = Depends(get_session)):
    card = _get(session, card_id)
    _check_access(card, principal)
    return _out(session, card)


# UC4.2 Заблокировать / разблокировать карту
@router.post("/cards/{card_id}/block", response_model=CardOut)
def block_card(card_id: int, data: ReasonIn, principal: Principal = Depends(get_principal),
               session: Session = Depends(get_session)):
    card = _get(session, card_id)
    _check_access(card, principal)  # гражданин может заблокировать свою карту (например, при потере)
    if card.status == "blocked":
        raise HTTPException(status.HTTP_409_CONFLICT, "Карта уже заблокирована")
    if card.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, "Заблокировать можно только действующую карту")
    log_status(session, card, "blocked", data.reason, principal.user_id)
    session.commit()
    return _out(session, card)


@router.post("/cards/{card_id}/unblock", response_model=CardOut)
def unblock_card(card_id: int, data: ReasonIn, principal: Principal = Depends(require_roles(*STAFF)),
                 session: Session = Depends(get_session)):
    card = _get(session, card_id)
    if card.status != "blocked":
        raise HTTPException(status.HTTP_409_CONFLICT, "Карта не заблокирована")
    log_status(session, card, "active", data.reason, principal.user_id)
    session.commit()
    return _out(session, card)


# UC4.3 Продлить или перевыпустить карту
@router.post("/cards/{card_id}/renew", response_model=CardOut)
def renew_card(card_id: int, data: RenewIn, principal: Principal = Depends(require_roles(*STAFF)),
               session: Session = Depends(get_session)):
    card = _get(session, card_id)
    if card.status in ("blocked", "replaced"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Эту карту продлить нельзя")
    renew(session, card, data.years, principal.user_id, f"Продлена на {data.years} лет")
    session.commit()
    return _out(session, card)


@router.post("/cards/{card_id}/reissue", response_model=CardOut, status_code=201)
def reissue_card(card_id: int, data: ReissueIn, principal: Principal = Depends(require_roles(*STAFF)),
                 session: Session = Depends(get_session)):
    old = _get(session, card_id)
    if old.status == "replaced":
        raise HTTPException(status.HTTP_409_CONFLICT, "Карта уже заменена")
    new = reissue(session, old, data.application_id, data.valid_years, principal.user_id, data.reason)
    session.commit()
    session.refresh(new)
    return _out(session, new)
