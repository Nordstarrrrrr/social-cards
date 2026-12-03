from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session, select

from . import events
from .auth import STAFF, Principal, get_principal, require_roles
from .clients import ServiceUnavailable, get_benefit_ids, get_birth_date
from .db import get_session
from .models import Application, ApplicationDocument, ApplicationStatusHistory
from .services import apply_verification_result, set_status
from .schemas import (ApplicationIn, ApplicationOut, DecisionIn, DocumentOut,
                      HistoryOut, VerificationResultIn)

router = APIRouter(tags=["applications"])
staff_only = Depends(require_roles(*STAFF))


def _out(session: Session, app_obj: Application) -> ApplicationOut:
    docs = session.exec(select(ApplicationDocument).where(ApplicationDocument.application_id == app_obj.id)
                        .order_by(ApplicationDocument.id)).all()
    history = session.exec(select(ApplicationStatusHistory)
                           .where(ApplicationStatusHistory.application_id == app_obj.id)
                           .order_by(ApplicationStatusHistory.id)).all()
    return ApplicationOut(
        id=app_obj.id, citizen_id=app_obj.citizen_id, type=app_obj.type, category_id=app_obj.category_id,
        status=app_obj.status, created_at=app_obj.created_at, updated_at=app_obj.updated_at,
        reviewer_id=app_obj.reviewer_id, decision_comment=app_obj.decision_comment,
        documents=[DocumentOut.model_validate(d) for d in docs],
        history=[HistoryOut.model_validate(h) for h in history],
    )


def _get(session: Session, application_id: int) -> Application:
    app_obj = session.get(Application, application_id)
    if app_obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Заявление не найдено")
    return app_obj


# UC2.1 Подать заявление
@router.post("/applications", response_model=ApplicationOut, status_code=201)
def submit_application(data: ApplicationIn, request: Request,
                       principal: Principal = Depends(require_roles("citizen")),
                       session: Session = Depends(get_session)):
    try:
        birth_date = get_birth_date(request.headers["authorization"])  # данные гражданина из user-service
    except ServiceUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Сервис пользователей недоступен")
    app_obj = Application(citizen_id=principal.user_id, type=data.type, category_id=data.category_id)
    session.add(app_obj)
    session.flush()
    for doc in data.documents:
        session.add(ApplicationDocument(application_id=app_obj.id, doc_type=doc.doc_type, file_ref=doc.file_ref))
    set_status(session, app_obj, "new", principal.user_id)
    set_status(session, app_obj, "checking", principal.user_id)  # дальше заявление идёт на проверку права
    session.commit()
    session.refresh(app_obj)
    events.publish("ApplicationSubmitted", {
        "application_id": app_obj.id, "citizen_id": app_obj.citizen_id, "type": app_obj.type,
        "category_id": app_obj.category_id, "birth_date": birth_date.isoformat() if birth_date else None,
        "document_types": [d.doc_type for d in data.documents],
    })
    return _out(session, app_obj)


# UC2.2 Посмотреть статус заявления
@router.get("/applications/my", response_model=list[ApplicationOut])
def my_applications(principal: Principal = Depends(get_principal), session: Session = Depends(get_session)):
    apps = session.exec(select(Application).where(Application.citizen_id == principal.user_id)
                        .order_by(Application.id.desc())).all()
    return [_out(session, a) for a in apps]


@router.get("/applications", response_model=list[ApplicationOut], dependencies=[staff_only])
def application_queue(status_filter: str | None = None, session: Session = Depends(get_session)):
    query = select(Application).order_by(Application.id)
    if status_filter:
        query = query.where(Application.status == status_filter)
    return [_out(session, a) for a in session.exec(query)]


@router.get("/applications/{application_id}", response_model=ApplicationOut)
def get_application(application_id: int, principal: Principal = Depends(get_principal),
                    session: Session = Depends(get_session)):
    app_obj = _get(session, application_id)
    if not principal.is_staff and app_obj.citizen_id != principal.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Это чужое заявление")
    return _out(session, app_obj)


# Результат проверки права на льготу вручную (обычно его присылает benefit-service событием EligibilityChecked)
@router.post("/applications/{application_id}/verification-result", response_model=ApplicationOut)
def verification_result(application_id: int, data: VerificationResultIn,
                        principal: Principal = Depends(require_roles(*STAFF)),
                        session: Session = Depends(get_session)):
    app_obj = _get(session, application_id)
    if not apply_verification_result(session, app_obj, data.passed, data.comment, principal.user_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Заявление сейчас не на проверке")
    session.commit()
    session.refresh(app_obj)
    return _out(session, app_obj)


# UC2.3 Рассмотреть заявление
@router.post("/applications/{application_id}/decision", response_model=ApplicationOut)
def decide(application_id: int, data: DecisionIn, request: Request,
           principal: Principal = Depends(require_roles(*STAFF)),
           session: Session = Depends(get_session)):
    app_obj = _get(session, application_id)
    if app_obj.status != "on_review":
        raise HTTPException(status.HTTP_409_CONFLICT, "Заявление сейчас не на рассмотрении")
    if not data.approved and not data.comment:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "При отклонении нужно указать причину")
    benefit_ids: list[int] = []
    if data.approved:
        try:  # список льгот категории нужен карте, запрашиваем его до сохранения решения
            benefit_ids = get_benefit_ids(app_obj.category_id, request.headers["authorization"])
        except ServiceUnavailable:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Сервис льгот недоступен")
    app_obj.reviewer_id = principal.user_id
    app_obj.decision_comment = data.comment
    set_status(session, app_obj, "approved" if data.approved else "rejected", principal.user_id)
    session.commit()
    session.refresh(app_obj)
    if data.approved:
        events.publish("ApplicationApproved", {
            "application_id": app_obj.id, "citizen_id": app_obj.citizen_id, "type": app_obj.type,
            "category_id": app_obj.category_id, "benefit_ids": benefit_ids,
        })
    return _out(session, app_obj)


# Заявление выполнено (карта выпущена)
@router.post("/applications/{application_id}/complete", response_model=ApplicationOut)
def complete(application_id: int, principal: Principal = Depends(require_roles(*STAFF)),
             session: Session = Depends(get_session)):
    app_obj = _get(session, application_id)
    if app_obj.status != "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "Заявление не одобрено")
    set_status(session, app_obj, "completed", principal.user_id)
    session.commit()
    session.refresh(app_obj)
    return _out(session, app_obj)
