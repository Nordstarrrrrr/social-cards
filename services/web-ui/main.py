from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse, Response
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
    return application_page(request, token, submitted=submitted)


@app.post("/applications")
def submit_application(
    request: Request,
    category_id: int = Form(gt=0),
    doc_type: str = Form(min_length=1),
    file_ref: str = Form(min_length=1),
):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    file_ref = file_ref.strip()
    if not file_ref:
        return application_page(
            request, token, form_error="Укажи название документа.", status_code=400
        )

    try:
        result = httpx.post(
            f"{APPLICATION_API}/applications",
            json={
                "type": "issue",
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
):
    try:
        result = httpx.get(
            f"{APPLICATION_API}/applications",
            params={"status_filter": "on_review"},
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
            "form_error": form_error,
        },
        status_code=status_code,
    )


@app.get("/staff/applications")
def staff_applications(request: Request, approved: int | None = None):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    return staff_page(request, token, approved=approved)


@app.post("/staff/applications/{application_id}/approve")
def approve_application(
    request: Request, application_id: int, comment: str = Form(max_length=500)
):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)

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
def admin_users(request: Request, updated: int | None = None):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/", status_code=303)
    message = f"Роль пользователя № {updated} сохранена." if updated else ""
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

