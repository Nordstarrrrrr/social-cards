from datetime import date

from sqlmodel import Session, select

from .models import (Category, EligibilityRule, VerificationRequest,
                     VerificationResult, utcnow)


def calc_age(birth: date) -> int:
    today = date.today()
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def run_verification(session: Session, application_id: int, citizen_id: int, category: Category,
                     birth_date: date | None, document_types: list[str]
                     ) -> tuple[VerificationRequest, list[tuple[str, bool, str]]]:
    """Проверяет документы, возраст и категорию заявителя, сохраняет результаты (commit делает вызывающий)."""
    req = VerificationRequest(application_id=application_id, citizen_id=citizen_id, category_id=category.id)
    session.add(req)
    session.flush()

    checks: list[tuple[str, bool, str]] = []
    checks.append(("category", category.is_active,
                   "Категория действует" if category.is_active else "Категория отключена"))
    rules = session.exec(select(EligibilityRule).where(EligibilityRule.category_id == category.id)).all()
    if not rules:
        checks.append(("category", False, "Для категории не заданы правила"))
    age = calc_age(birth_date) if birth_date else None
    for rule in rules:
        if rule.required_doc_type:
            ok = rule.required_doc_type in document_types
            checks.append(("documents", ok, f"Документ «{rule.required_doc_type}»: "
                                            + ("есть" if ok else "не предъявлен")))
        if rule.min_age is not None or rule.max_age is not None:
            low = rule.min_age if rule.min_age is not None else "-"
            high = rule.max_age if rule.max_age is not None else "-"
            if age is None:
                checks.append(("age", False, "Дата рождения заявителя неизвестна"))
            else:
                ok = (rule.min_age is None or age >= rule.min_age) and (rule.max_age is None or age <= rule.max_age)
                checks.append(("age", ok, f"Возраст {age}, допустимо от {low} до {high}"))

    for check_type, passed, details in checks:
        session.add(VerificationResult(request_id=req.id, check_type=check_type, passed=passed, details=details))
    req.status = "passed" if all(c[1] for c in checks) else "failed"
    req.finished_at = utcnow()
    session.add(req)
    return req, checks
