# Социальные карты: микросервисы

АИС оформления и учёта социальных карт и документов, дающих льготы.
Архитектура взята из ЛР №1: четыре микросервиса, у каждого своя база данных.

| Сервис | Контекст | БД | Порт |
|---|---|---|---|
| user-service | Пользователи и доступ (UC1.1–1.3) | users_db | 8001 |
| application-service | Заявления (UC2.1–2.3) | applications_db | 8002 |
| benefit-service | Льготы, категории и проверка права (UC3.1–3.6) | benefits_db | 8003 |
| card-service | Карты и документы (UC4.1–4.3) | cards_db | 8004 |

Все сервисы написаны на FastAPI + SQLModel, данные хранятся в PostgreSQL.
Токен, выданный в user-service при входе, принимают все остальные сервисы (общий `JWT_SECRET`).
Таблицы создаются автоматически при старте, в benefit-service загружаются демо-данные
(4 категории, 3 льготы, правила).

## Запуск

```
copy .env.example .env        (Linux/macOS: cp .env.example .env)
docker compose up --build
```

| Что | Адрес |
|---|---|
| Swagger user-service | http://localhost:8001/docs |
| Swagger application-service | http://localhost:8002/docs |
| Swagger benefit-service | http://localhost:8003/docs |
| Swagger card-service | http://localhost:8004/docs |
| Просмотр баз данных (Adminer) | http://localhost:8080 |
| Веб-интерфейс RabbitMQ | http://localhost:15672 (guest / guest) |

**Adminer:** System = PostgreSQL, Server = `postgres`, Username/Password = из `.env`
(по умолчанию `postgres` / `postgres`), Database = `users_db`, `applications_db`,
`benefits_db` или `cards_db`.

Администратор создаётся автоматически: `admin@example.com` / `admin12345` (из `.env`).
Роль `admin` может делать всё, что и `employee`.

## Как сервисы общаются: события RabbitMQ

Сервисы публикуют события в один обменник `social-cards` (тип topic). У каждого сервиса своя очередь.

| Событие | Кто отправляет | Кто получает | Что происходит |
|---|---|---|---|
| ApplicationSubmitted | application-service | benefit-service | заявление подано, проверяется право на льготу |
| EligibilityChecked | benefit-service | application-service | результат проверки: заявление идёт сотруднику или отклоняется |
| ApplicationApproved | application-service | card-service | заявление одобрено: выпуск, продление или перевыпуск карты |
| CardIssued | card-service | application-service | карта готова, заявление получает статус «выполнено» |

Кроме событий есть два прямых запроса: application-service берёт дату рождения гражданина у
user-service и список льгот категории у benefit-service (токен пользователя пересылается дальше).
Запросы вручную (`POST /verifications`, `.../verification-result`, `POST /cards`, `.../complete`) тоже
работают, их можно использовать, если брокер выключен.

## Сценарий показа

Токен получают в Swagger user-service через `POST /auth/login`. В любом Swagger
нажимается кнопка **Authorize** и вставляется `access_token` (без слова Bearer).

1. **user-service** `POST /auth/register`: регистрация гражданина (UC1.1). Дата рождения нужна для проверки возраста.
2. `POST /auth/login` для администратора и для гражданина (UC1.2), сохранить оба токена.
3. **benefit-service**: `GET /categories`, `GET /categories/1/benefits`: категории, льготы и правила (UC3.3).
4. **application-service** (токен гражданина): `POST /applications` (UC2.1)
   ```json
   {"type": "issue", "category_id": 1,
    "documents": [{"doc_type": "pension_certificate", "file_ref": "scan.pdf"}]}
   ```
5. Через секунду `GET /applications/my` (UC2.2): статус уже `on_review`. Проверку сделал benefit-service
   по событию. Результат проверки: **benefit-service** `GET /verifications/1` с токеном администратора (UC3.6).
6. **application-service** (токен администратора): `POST /applications/1/decision` с `{"approved": true, "comment": "ок"}` (UC2.3).
7. Через секунду заявление получит статус `completed`, а в **card-service** `GET /cards/my`
   (токен гражданина) появится выпущенная карта с льготами (UC4.1).
8. Продление и перевыпуск: подать новое заявление с `"type": "renew"` или `"reissue"` и повторить шаги 4–6.
   Заявление без нужных документов (например, категория 3 и документ `passport`) отклоняется автоматически.
9. **card-service**: `POST /cards/1/block` (токен гражданина), `POST /cards/1/unblock` (администратор) (UC4.2).
10. RabbitMQ http://localhost:15672: вкладки Exchanges (`social-cards`) и Queues (по очереди на сервис).
11. Adminer: показать заполненные таблицы в каждой из четырёх баз.

Вместо шагов 5–7 события можно показать в логах: `docker compose logs -f application-service benefit-service card-service`.

## Что пока не сделано

- Автоматическое истечение срока карты (статус `expired`).
- Если брокер недоступен в момент отправки события, оно теряется (нет повторной отправки).
- Графический интерфейс и итоговая упаковка в Docker (практики 3 и 4).

## Тесты

В каждом сервисе есть тесты, включая проверку обработчиков событий (запуск без Docker и без брокера):

```
cd services/user-service
python -m venv .venv
.venv\Scripts\activate          (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
pytest
```
