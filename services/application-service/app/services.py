from sqlmodel import Session

from .models import Application, ApplicationStatusHistory, utcnow

SYSTEM_USER_ID = 0  # изменения, сделанные автоматически по событиям


def set_status(session: Session, app_obj: Application, new_status: str, user_id: int) -> None:
    app_obj.status = new_status
    app_obj.updated_at = utcnow()
    session.add(app_obj)
    session.add(ApplicationStatusHistory(application_id=app_obj.id, status=new_status, changed_by=user_id))


def apply_verification_result(session: Session, app_obj: Application, passed: bool,
                              comment: str | None, user_id: int) -> bool:
    """Применяет результат проверки права на льготу. False, если заявление не на проверке."""
    if app_obj.status != "checking":
        return False
    if not passed:
        app_obj.decision_comment = comment or "Проверка права на льготу не пройдена"
    set_status(session, app_obj, "on_review" if passed else "rejected", user_id)
    return True
