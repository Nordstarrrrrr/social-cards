from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from .auth import STAFF, get_principal, require_roles
from .db import get_session
from .models import (Benefit, Category, CategoryBenefit, EligibilityRule,
                     ExternalRequest, VerificationRequest, VerificationResult,
                     utcnow)
from .verification import run_verification
from .schemas import (BenefitIn, BenefitOut, BenefitPeriodOut, BenefitUpdate,
                      CategoryBenefitsOut, CategoryIn, CategoryOut,
                      CategoryUpdate, ExternalCheckIn, ExternalOut, LinkIn,
                      ResultOut, RuleIn, RuleOut, VerificationIn,
                      VerificationOut)

router = APIRouter()
any_user = Depends(get_principal)
staff_only = Depends(require_roles(*STAFF))
admin_only = Depends(require_roles("admin"))


def _category(session: Session, category_id: int) -> Category:
    category = session.get(Category, category_id)
    if category is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Категория не найдена")
    return category


# ---------- UC3.1 Справочник категорий ----------
@router.get("/categories", response_model=list[CategoryOut], tags=["categories"], dependencies=[any_user])
def list_categories(active_only: bool = False, session: Session = Depends(get_session)):
    query = select(Category).order_by(Category.id)
    if active_only:
        query = query.where(Category.is_active == True)  # noqa: E712
    return session.exec(query).all()


@router.post("/categories", response_model=CategoryOut, status_code=201, tags=["categories"],
             dependencies=[staff_only])
def create_category(data: CategoryIn, session: Session = Depends(get_session)):
    if session.exec(select(Category).where(Category.name == data.name)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Категория с таким названием уже есть")
    category = Category(name=data.name, description=data.description)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


@router.patch("/categories/{category_id}", response_model=CategoryOut, tags=["categories"],
              dependencies=[staff_only])
def update_category(category_id: int, data: CategoryUpdate, session: Session = Depends(get_session)):
    category = _category(session, category_id)
    changes = data.model_dump(exclude_unset=True)
    new_name = changes.get("name")
    if new_name and new_name != category.name and session.exec(
            select(Category).where(Category.name == new_name)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Категория с таким названием уже есть")
    for key, value in changes.items():
        setattr(category, key, value)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


# ---------- UC3.2 Льготы и правила ----------
@router.get("/benefits", response_model=list[BenefitOut], tags=["benefits"], dependencies=[any_user])
def list_benefits(session: Session = Depends(get_session)):
    return session.exec(select(Benefit).order_by(Benefit.id)).all()


@router.post("/benefits", response_model=BenefitOut, status_code=201, tags=["benefits"],
             dependencies=[admin_only])
def create_benefit(data: BenefitIn, session: Session = Depends(get_session)):
    benefit = Benefit(**data.model_dump())
    session.add(benefit)
    session.commit()
    session.refresh(benefit)
    return benefit


@router.patch("/benefits/{benefit_id}", response_model=BenefitOut, tags=["benefits"],
              dependencies=[admin_only])
def update_benefit(benefit_id: int, data: BenefitUpdate, session: Session = Depends(get_session)):
    benefit = session.get(Benefit, benefit_id)
    if benefit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Льгота не найдена")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(benefit, key, value)
    session.add(benefit)
    session.commit()
    session.refresh(benefit)
    return benefit


@router.post("/categories/{category_id}/benefits", status_code=201, tags=["categories"],
             dependencies=[admin_only])
def link_benefit(category_id: int, data: LinkIn, session: Session = Depends(get_session)):
    _category(session, category_id)
    if session.get(Benefit, data.benefit_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Льгота не найдена")
    if data.valid_to is not None and data.valid_to < data.valid_from:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Дата окончания раньше даты начала")
    if session.get(CategoryBenefit, (category_id, data.benefit_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Льгота уже привязана к категории")
    session.add(CategoryBenefit(category_id=category_id, benefit_id=data.benefit_id,
                                valid_from=data.valid_from, valid_to=data.valid_to))
    session.commit()
    return {"category_id": category_id, "benefit_id": data.benefit_id}


@router.post("/categories/{category_id}/rules", response_model=RuleOut, status_code=201,
             tags=["categories"], dependencies=[admin_only])
def add_rule(category_id: int, data: RuleIn, session: Session = Depends(get_session)):
    _category(session, category_id)
    if data.min_age is not None and data.max_age is not None and data.min_age > data.max_age:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Минимальный возраст больше максимального")
    rule = EligibilityRule(category_id=category_id, **data.model_dump())
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


# ---------- UC3.3 Доступные льготы ----------
@router.get("/categories/{category_id}/benefits", response_model=CategoryBenefitsOut,
            tags=["categories"], dependencies=[any_user])
def category_benefits(category_id: int, session: Session = Depends(get_session)):
    category = _category(session, category_id)
    today = date.today()
    rows = session.exec(
        select(CategoryBenefit, Benefit)
        .join(Benefit, Benefit.id == CategoryBenefit.benefit_id)
        .where(CategoryBenefit.category_id == category_id, Benefit.is_active == True)  # noqa: E712
        .order_by(Benefit.id)
    ).all()
    benefits = [
        BenefitPeriodOut(id=b.id, name=b.name, type=b.type, description=b.description,
                         valid_from=cb.valid_from, valid_to=cb.valid_to)
        for cb, b in rows if cb.valid_to is None or cb.valid_to >= today
    ]
    rules = session.exec(select(EligibilityRule).where(EligibilityRule.category_id == category_id)).all()
    return CategoryBenefitsOut(category=CategoryOut.model_validate(category), benefits=benefits,
                               rules=[RuleOut.model_validate(r) for r in rules])


# ---------- Проверка права на льготу (UC3.4 - UC3.6) ----------
def _verification_out(session: Session, req: VerificationRequest) -> VerificationOut:
    results = session.exec(select(VerificationResult).where(VerificationResult.request_id == req.id)
                           .order_by(VerificationResult.id)).all()
    external = session.exec(select(ExternalRequest).where(ExternalRequest.request_id == req.id)
                            .order_by(ExternalRequest.id)).all()
    return VerificationOut(
        id=req.id, application_id=req.application_id, citizen_id=req.citizen_id,
        category_id=req.category_id, status=req.status, started_at=req.started_at,
        finished_at=req.finished_at,
        results=[ResultOut.model_validate(r) for r in results],
        external_requests=[ExternalOut.model_validate(e) for e in external],
    )


def _latest_request(session: Session, application_id: int) -> VerificationRequest:
    req = session.exec(select(VerificationRequest).where(VerificationRequest.application_id == application_id)
                       .order_by(VerificationRequest.id.desc())).first()
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Проверка по этому заявлению не найдена")
    return req


# UC3.4 Проверить документы заявителя вручную (обычно проверка запускается событием ApplicationSubmitted)
@router.post("/verifications", response_model=VerificationOut, status_code=201, tags=["verification"],
             dependencies=[staff_only])
def create_verification(data: VerificationIn, session: Session = Depends(get_session)):
    category = _category(session, data.category_id)
    req, _checks = run_verification(session, data.application_id, data.citizen_id, category,
                                    data.birth_date, data.document_types)
    session.commit()
    session.refresh(req)
    return _verification_out(session, req)


# UC3.5 Межведомственный запрос (пока заглушка: внешняя система «отвечает» подтверждением)
@router.post("/verifications/{application_id}/external-check", response_model=VerificationOut,
             tags=["verification"], dependencies=[staff_only])
def external_check(application_id: int, data: ExternalCheckIn, session: Session = Depends(get_session)):
    req = _latest_request(session, application_id)
    now = utcnow()
    session.add(ExternalRequest(request_id=req.id, system_name=data.system_name, sent_at=now,
                                response_status="confirmed", response_at=now))
    session.add(VerificationResult(request_id=req.id, check_type="category", passed=True,
                                   details=f"Данные подтверждены внешней системой «{data.system_name}»"))
    session.commit()
    return _verification_out(session, req)


# UC3.6 Посмотреть результат проверки
@router.get("/verifications/{application_id}", response_model=VerificationOut, tags=["verification"],
            dependencies=[staff_only])
def get_verification(application_id: int, session: Session = Depends(get_session)):
    return _verification_out(session, _latest_request(session, application_id))
