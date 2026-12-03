"""Запросы application-service к другим сервисам (токен пользователя пересылается дальше)."""
import os
from datetime import date

import httpx


class ServiceUnavailable(Exception):
    pass


def _get(base_env: str, path: str, auth_header: str) -> dict | None:
    base = os.getenv(base_env)
    if not base:
        return None  # сервис не настроен (например, при запуске без Docker)
    try:
        response = httpx.get(f"{base}{path}", headers={"Authorization": auth_header}, timeout=5)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise ServiceUnavailable(f"{base_env}: {exc}") from exc


def get_birth_date(auth_header: str) -> date | None:
    """Дата рождения гражданина из user-service."""
    data = _get("USER_SERVICE_URL", "/users/me", auth_header)
    if not data or not data.get("citizen"):
        return None
    return date.fromisoformat(data["citizen"]["birth_date"])


def get_benefit_ids(category_id: int, auth_header: str) -> list[int]:
    """Действующие льготы категории из benefit-service."""
    data = _get("BENEFIT_SERVICE_URL", f"/categories/{category_id}/benefits", auth_header)
    if not data:
        return []
    return [b["id"] for b in data["benefits"]]
