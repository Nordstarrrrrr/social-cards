from datetime import date
from pathlib import Path
import re
from uuid import uuid4
from typing import Literal

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

app = FastAPI()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

USER_API = "http://localhost:8001"
CARD_API = "http://localhost:8004"
COOKIE_NAME = "social_cards_access"


def login_page(request: Request, error: str = "", status_code: int = 200):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"error": error, "cards": None},
        status_code=status_code,
    )


@app.get("/")
def index(request: Request):
    return login_page(request)


@app.post("/login")
def login(request: Request, email: str = Form(), password: str = Form()):
    try:
        result = httpx.post(
            f"{USER_API}/auth/login",
            json={"email": email, "password": password},
            timeout=5,
        )
    except httpx.RequestError:
        return login_page(request, "Сервис пользователей недоступен.", 503)

    if result.status_code in (401, 403):
        return login_page(request, "Проверь данные для входа и статус аккаунта.", 401)
    if not result.is_success:
        return login_page(request, "Сервис не смог выполнить вход.", 502)

    token = result.json()["access_token"]
    try:
        profile = httpx.get(
            f"{USER_API}/users/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
    except httpx.RequestError:
        return login_page(request, "Сервис пользователей недоступен.", 503)

    if not profile.is_success:
        return login_page(request, "Не удалось получить профиль пользователя.", 502)

    destination = {
        "admin": "/admin/users",
        "employee": "/staff/applications",
    }.get(profile.json()["role"], "/cards")
    response = RedirectResponse(destination, status_code=303)
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="strict")
    return response


@app.get("/cards")
def cards(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)

    profile_for(request)
    try:
        result = httpx.get(
            f"{CARD_API}/cards/my",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
    except httpx.RequestError:
        return login_page(request, "Сервис карт недоступен.", 503)

    if result.status_code in (401, 403):
        return login_page(request, "Войди снова, чтобы открыть карты.", 401)
    if not result.is_success:
        return login_page(request, "Не удалось получить карты.", 502)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"cards": result.json(), "error": ""},
    )


@app.post("/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(COOKIE_NAME)
    return response


APPLICATION_API = "http://localhost:8002"
BENEFIT_API = "http://localhost:8003"

APPLICATION_STATUSES = {
    "new": "Создано",
    "checking": "На автоматической проверке",
    "on_review": "На рассмотрении",
    "approved": "Одобрено",
    "rejected": "Отклонено",
    "completed": "Выполнено",
}


def application_page(
    request: Request,
    token: str,
    submitted: int | None = None,
    form_error: str = "",
    status_code: int = 200,
):
    try:
        with httpx.Client(
            headers={"Authorization": f"Bearer {token}"}, timeout=5
        ) as client:
            applications = client.get(f"{APPLICATION_API}/applications/my")
            categories = client.get(
                f"{BENEFIT_API}/categories", params={"active_only": "true"}
            )
    except httpx.RequestError:
        return templates.TemplateResponse(
            request=request,
            name="applications.html",
            context={
                "page_error": "Не удалось связаться с сервисами. Обнови страницу позже."
            },
            status_code=503,
        )

    if any(response.status_code in (401, 403) for response in (applications, categories)):
        return login_page(request, "Войди снова, чтобы открыть заявления.", 401)
    if not applications.is_success or not categories.is_success:
        return templates.TemplateResponse(
            request=request,
            name="applications.html",
            context={"page_error": "Не удалось загрузить заявления или категории."},
            status_code=502,
        )

    records = applications.json()
    return templates.TemplateResponse(
        request=request,
        name="applications.html",
        context={
            "applications": records,
            "categories": categories.json(),
            "statuses": APPLICATION_STATUSES,
            "submitted": submitted if any(item["id"] == submitted for item in records) else None,
            "form_error": form_error,
        },
        status_code=status_code,
    )


@app.get("/applications")
def my_applications(request: Request, submitted: int | None = None):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    profile_for(request, ("citizen",))
    return application_page(request, token, submitted=submitted)


@app.post("/applications")
def submit_application(
    request: Request,
    category_id: int = Form(gt=0),
    doc_type: str = Form(min_length=1),
    file_ref: str = Form(""),
    kind: Literal["issue", "renew", "reissue"] = Form("issue"),
    document: UploadFile | None = File(None),
):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    profile_for(request, ("citizen",))
    file_ref = file_ref.strip()
    uploaded = document is not None and bool(document.filename)
    if uploaded:
        try:
            file_ref = save_document(document)
        except (ServiceError, OSError) as exc:
            message = exc.message if isinstance(exc, ServiceError) else "Не удалось сохранить файл."
            return application_page(request, token, form_error=message, status_code=400)
    if not file_ref:
        return application_page(
            request, token, form_error="Укажи название документа.", status_code=400
        )

    try:
        result = httpx.post(
            f"{APPLICATION_API}/applications",
            json={
                "type": kind,
                "category_id": category_id,
                "documents": [{"doc_type": doc_type, "file_ref": file_ref}],
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
    except httpx.RequestError:
        return application_page(
            request,
            token,
            form_error="Ответ не получен. Перед повторной отправкой проверь список заявлений.",
            status_code=503,
        )

    if uploaded and 400 <= result.status_code < 500:
        (UPLOADS / file_ref.split(":", 1)[1]).unlink(missing_ok=True)
    if result.status_code == 401:
        return login_page(request, "Войди снова, чтобы подать заявление.", 401)
    if result.status_code == 403:
        return application_page(
            request, token, form_error="Подать заявление может только гражданин.", status_code=403
        )
    if not result.is_success:
        return application_page(
            request,
            token,
            form_error="Не удалось подать заявление. Проверь категорию и документ.",
            status_code=400 if result.status_code < 500 else 502,
        )

    return RedirectResponse(f"/applications?submitted={result.json()['id']}", status_code=303)


def staff_page(
    request: Request,
    token: str,
    approved: int | None = None,
    form_error: str = "",
    status_code: int = 200,
    show_all: bool = False,
):
    try:
        result = httpx.get(
            f"{APPLICATION_API}/applications",
            params={} if show_all else {"status_filter": "on_review"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
    except httpx.RequestError:
        result = None

    if result is not None and result.status_code == 401:
        return login_page(request, "Войди снова, чтобы открыть очередь.", 401)
    if result is not None and result.status_code == 403:
        return templates.TemplateResponse(
            request=request,
            name="staff.html",
            context={"page_error": "Очередь доступна сотрудникам и администраторам."},
            status_code=403,
        )
    if result is None or not result.is_success:
        return templates.TemplateResponse(
            request=request,
            name="staff.html",
            context={"page_error": "Не удалось загрузить очередь заявлений."},
            status_code=503,
        )

    return templates.TemplateResponse(
        request=request,
        name="staff.html",
        context={
            "applications": result.json(),
            "approved": approved,
            "statuses": APPLICATION_STATUSES,
            "form_error": form_error,
        },
        status_code=status_code,
    )


@app.get("/staff/applications")
def staff_applications(request: Request, approved: int | None = None, show_all: bool = False):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    profile_for(request, STAFF_ROLES)
    return staff_page(request, token, approved=approved, show_all=show_all)


@app.post("/staff/applications/{application_id}/approve")
def approve_application(
    request: Request, application_id: int, comment: str = Form(max_length=500)
):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)

    profile_for(request, STAFF_ROLES)
    try:
        result = httpx.post(
            f"{APPLICATION_API}/applications/{application_id}/decision",
            json={"approved": True, "comment": comment.strip()},
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
    except httpx.RequestError:
        return staff_page(
            request,
            token,
            form_error="Ответ не получен. Проверь очередь перед повторным одобрением.",
            status_code=503,
        )

    if result.status_code == 401:
        return login_page(request, "Войди снова, чтобы принять решение.", 401)
    if result.status_code == 403:
        return staff_page(request, token, form_error="Действие доступно сотруднику.", status_code=403)
    if result.status_code == 409:
        return staff_page(
            request, token, form_error="Заявление уже снято с рассмотрения.", status_code=409
        )
    if not result.is_success:
        return staff_page(
            request, token, form_error="Не удалось одобрить заявление.", status_code=502
        )
    return RedirectResponse(f"/staff/applications?approved={application_id}", status_code=303)


def admin_users_page(
    request: Request, token: str, message: str = "", error: str = "", status_code: int = 200
):
    users = []
    try:
        result = httpx.get(
            f"{USER_API}/users", headers={"Authorization": f"Bearer {token}"}, timeout=5
        )
    except httpx.RequestError:
        result = None

    if result is not None and result.status_code == 401:
        return login_page(request, "Войди снова, чтобы открыть список пользователей.", 401)
    if result is not None and result.status_code == 403:
        error, status_code = "Раздел доступен только администратору.", 403
    elif result is None or not result.is_success:
        error, status_code = "Не удалось загрузить список пользователей.", 503
    else:
        users = result.json()

    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "users": users, "message": message, "error": error, "can_list": bool(users)
        },
        status_code=status_code,
    )


@app.get("/admin/users")
def admin_users(request: Request, updated: int | None = None, status_updated: int | None = None):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    message = f"Роль пользователя № {updated} сохранена." if updated else ""
    if status_updated:
        message = f"Статус пользователя № {status_updated} сохранён."
    return admin_users_page(request, token, message=message)


@app.post("/admin/users/{user_id}/role")
def change_role(
    request: Request, user_id: int, role: Literal["citizen", "employee"] = Form()
):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)

    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        return Response(status_code=403)

    try:
        result = httpx.patch(
            f"{USER_API}/users/{user_id}",
            json={"role": role},
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
    except httpx.RequestError:
        return admin_users_page(
            request, token, error="Ответ не получен. Проверь текущую роль в списке.", status_code=503
        )
    if result.status_code == 401:
        return login_page(request, "Войди снова, чтобы изменить роль.", 401)
    if result.status_code == 403:
        return admin_users_page(
            request, token, error="Изменить роль может только администратор.", status_code=403
        )
    if result.status_code in (400, 404):
        return admin_users_page(request, token, error=result.json()["detail"], status_code=result.status_code)
    if not result.is_success:
        return admin_users_page(request, token, error="Не удалось изменить роль.", status_code=502)
    return RedirectResponse(f"/admin/users?updated={user_id}", status_code=303)



UPLOADS = Path(__file__).parent / "uploads"
UPLOAD_KINDS = {".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff",
                ".jpeg": b"\xff\xd8\xff"}
STAFF_ROLES = ("employee", "admin")
API_ROOTS = {"users": USER_API, "applications": APPLICATION_API, "benefits": BENEFIT_API, "cards": CARD_API}


class ServiceError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def api(request, service, path, method="GET", **kwargs):
    token = request.cookies.get(COOKIE_NAME)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        result = httpx.request(method, f"{API_ROOTS[service]}{path}", headers=headers, timeout=8, **kwargs)
    except httpx.RequestError as exc:
        raise ServiceError(503, "Сервис недоступен. Перед повтором проверь результат операции.") from exc
    if not result.is_success:
        if result.status_code >= 500:
            raise ServiceError(502, "Сервис не смог выполнить операцию. Проверь её результат перед повтором.")
        detail = result.json().get("detail") if "application/json" in result.headers.get("content-type", "") else None
        raise ServiceError(
            result.status_code,
            detail if isinstance(detail, str) else "Проверь данные формы и права доступа.",
        )
    return result.json()


def profile_for(request, roles=()):
    if not request.cookies.get(COOKIE_NAME):
        raise ServiceError(401, "Войди, чтобы открыть этот раздел.")
    profile = api(request, "users", "/users/me")
    if roles and profile["role"] not in roles:
        raise ServiceError(403, "Этот раздел недоступен твоей роли.")
    return profile


@app.exception_handler(ServiceError)
def service_error_page(request, error):
    if error.status == 401:
        return login_page(request, error.message, 401)
    return screen(request, "error", "Операция не выполнена", status=error.status, error=error.message)


def screen(request, view, title, *, status=200, **context):
    return templates.TemplateResponse(
        request=request, name="extended.html", status_code=status,
        context={"view": view, "title": title, "statuses": APPLICATION_STATUSES, **context},
        headers={"Cache-Control": "no-store"},
    )


@app.middleware("http")
async def check_form_origin(request, call_next):
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
            return Response(status_code=403)
    return await call_next(request)


@app.get("/register")
def registration_form(request: Request):
    return screen(request, "register", "Регистрация гражданина")


@app.post("/register")
def register(
    request: Request,
    email: str = Form(), phone: str = Form(), password: str = Form(min_length=8),
    first_name: str = Form(), last_name: str = Form(), middle_name: str = Form(""),
    birth_date: date = Form(), snils: str = Form(), address: str = Form(),
):
    try:
        api(request, "users", "/auth/register", "POST", json={
            "email": email, "phone": phone, "password": password, "first_name": first_name,
            "last_name": last_name, "middle_name": middle_name or None,
            "birth_date": birth_date.isoformat(), "snils": snils, "address": address,
        })
    except ServiceError as exc:
        return screen(request, "register", "Регистрация гражданина", status=exc.status, error=exc.message)
    return screen(request, "registered", "Учётная запись создана")


@app.post("/admin/users/{user_id}/status")
def change_user_status(request: Request, user_id: int, status: Literal["active", "blocked"] = Form()):
    profile_for(request, ("admin",))
    api(request, "users", f"/users/{user_id}", "PATCH", json={"status": status})
    return RedirectResponse(f"/admin/users?status_updated={user_id}", status_code=303)


@app.get("/benefits")
def benefit_catalog(request: Request, category_id: int | None = None):
    profile = profile_for(request)
    categories = api(request, "benefits", "/categories", params={"active_only": "true"})
    selected = None
    if category_id is not None:
        selected = api(request, "benefits", f"/categories/{category_id}/benefits")
    return screen(request, "benefits", "Категории и льготы", categories=categories,
                  selected=selected, role=profile["role"])


@app.get("/staff/catalog")
def manage_catalog(request: Request, saved: bool = False):
    profile = profile_for(request, STAFF_ROLES)
    categories = api(request, "benefits", "/categories")
    benefits = api(request, "benefits", "/benefits") if profile["role"] == "admin" else []
    return screen(request, "catalog", "Управление справочниками", categories=categories,
                  benefits=benefits, role=profile["role"], saved=saved)


@app.post("/staff/catalog/categories")
def save_category(
    request: Request, name: str = Form(min_length=1), description: str = Form(""),
    category_id: int = Form(0), is_active: bool = Form(True),
):
    profile_for(request, STAFF_ROLES)
    payload = {"name": name.strip(), "description": description.strip()}
    if not payload["name"]:
        raise ServiceError(400, "Укажи название категории.")
    if category_id:
        payload["is_active"] = is_active
        api(request, "benefits", f"/categories/{category_id}", "PATCH", json=payload)
    else:
        api(request, "benefits", "/categories", "POST", json=payload)
    return RedirectResponse("/staff/catalog?saved=true", status_code=303)


@app.post("/staff/catalog/benefits")
def save_benefit(
    request: Request, name: str = Form(min_length=1),
    benefit_type: Literal["transport", "discount", "payment"] = Form(),
    description: str = Form(""), benefit_id: int = Form(0), is_active: bool = Form(True),
):
    profile_for(request, ("admin",))
    payload = {"name": name.strip(), "type": benefit_type, "description": description.strip()}
    if not payload["name"]:
        raise ServiceError(400, "Укажи название льготы.")
    if benefit_id:
        payload["is_active"] = is_active
        api(request, "benefits", f"/benefits/{benefit_id}", "PATCH", json=payload)
    else:
        api(request, "benefits", "/benefits", "POST", json=payload)
    return RedirectResponse("/staff/catalog?saved=true", status_code=303)


@app.post("/staff/catalog/link")
def link_benefit(
    request: Request, category_id: int = Form(gt=0), benefit_id: int = Form(gt=0),
    valid_from: date = Form(), valid_to: date | None = Form(None),
):
    profile_for(request, ("admin",))
    api(request, "benefits", f"/categories/{category_id}/benefits", "POST", json={
        "benefit_id": benefit_id, "valid_from": valid_from.isoformat(),
        "valid_to": valid_to.isoformat() if valid_to else None,
    })
    return RedirectResponse("/staff/catalog?saved=true", status_code=303)


@app.post("/staff/catalog/rules")
def add_rule(
    request: Request, category_id: int = Form(gt=0), required_doc_type: str = Form(""),
    min_age: int | None = Form(None, ge=0), max_age: int | None = Form(None, ge=0),
    description: str = Form(""),
):
    profile_for(request, ("admin",))
    api(request, "benefits", f"/categories/{category_id}/rules", "POST", json={
        "required_doc_type": required_doc_type.strip() or None, "min_age": min_age,
        "max_age": max_age, "description": description.strip() or None,
    })
    return RedirectResponse("/staff/catalog?saved=true", status_code=303)


@app.get("/applications/{application_id}")
def application_details(request: Request, application_id: int, decision_saved: bool = False):
    profile = profile_for(request)
    application = api(request, "applications", f"/applications/{application_id}")
    verification = None
    if profile["role"] in STAFF_ROLES:
        try:
            verification = api(request, "benefits", f"/verifications/{application_id}")
        except ServiceError as exc:
            if exc.status != 404:
                raise
    return screen(request, "details", f"Заявление № {application_id}", application=application,
                  role=profile["role"], verification=verification, decision_saved=decision_saved)


@app.post("/staff/applications/{application_id}/reject")
def reject_application(request: Request, application_id: int, comment: str = Form(max_length=500)):
    profile_for(request, STAFF_ROLES)
    if not comment.strip():
        raise ServiceError(400, "Укажи причину отклонения.")
    api(request, "applications", f"/applications/{application_id}/decision", "POST",
        json={"approved": False, "comment": comment.strip()})
    return RedirectResponse(f"/applications/{application_id}?decision_saved=true", status_code=303)


@app.post("/staff/applications/{application_id}/external-check")
def external_check(request: Request, application_id: int, system_name: str = Form(max_length=120)):
    profile_for(request, STAFF_ROLES)
    api(request, "benefits", f"/verifications/{application_id}/external-check", "POST",
        json={"system_name": system_name.strip() or "ПФР (учебная заглушка)"})
    return RedirectResponse(f"/applications/{application_id}", status_code=303)


def save_document(upload):
    extension = Path(upload.filename or "").suffix.lower()
    if extension not in UPLOAD_KINDS:
        raise ServiceError(400, "Выбери PDF, PNG или JPEG.")
    maximum = 5 * 1024 * 1024
    content = upload.file.read(maximum + 1)
    if not content.startswith(UPLOAD_KINDS[extension]) or len(content) > maximum:
        raise ServiceError(400, "Файл должен соответствовать своему формату и весить до 5 МБ.")
    UPLOADS.mkdir(exist_ok=True)
    key = f"{uuid4().hex}{extension}"
    with (UPLOADS / key).open("xb") as target:
        target.write(content)
    return f"ui-upload:{key}"


@app.get("/applications/{application_id}/documents/{position}")
def application_document(request: Request, application_id: int, position: int):
    profile_for(request)
    application = api(request, "applications", f"/applications/{application_id}")
    documents = application["documents"]
    if not 0 <= position < len(documents):
        raise ServiceError(404, "Документ не найден.")
    ref = documents[position]["file_ref"]
    match = re.fullmatch(r"ui-upload:([a-f0-9]{32}\.(?:pdf|png|jpe?g))", ref)
    if not match or not (UPLOADS / match[1]).is_file():
        raise ServiceError(404, "Для этого заявления сохранена только ссылка на документ.")
    return FileResponse(UPLOADS / match[1], media_type="application/octet-stream",
                        filename=f"document{Path(match[1]).suffix}",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.get("/staff/cards")
def staff_cards(request: Request, citizen_id: int | None = None):
    profile_for(request, STAFF_ROLES)
    params = {"citizen_id": citizen_id} if citizen_id else {}
    cards = api(request, "cards", "/cards", params=params)
    return screen(request, "cards", "Карты граждан", cards=cards, citizen_id=citizen_id)


@app.get("/cards/{card_id}")
def card_details(request: Request, card_id: int, changed: bool = False):
    profile = profile_for(request)
    card = api(request, "cards", f"/cards/{card_id}")
    return screen(request, "card", f"Карта № {card['card_number']}", card=card,
                  role=profile["role"], changed=changed)


@app.post("/cards/{card_id}/{action}")
def change_card_status(
    request: Request, card_id: int, action: Literal["block", "unblock"],
    reason: str = Form(max_length=300),
):
    profile_for(request, STAFF_ROLES if action == "unblock" else ())
    if not reason.strip():
        raise ServiceError(400, "Укажи причину изменения статуса карты.")
    api(request, "cards", f"/cards/{card_id}/{action}", "POST", json={"reason": reason.strip()})
    return RedirectResponse(f"/cards/{card_id}?changed=true", status_code=303)

