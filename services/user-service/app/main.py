from contextlib import asynccontextmanager

from fastapi import FastAPI

from .routes import auth_router, users_router
from .seed import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="user-service", description="Пользователи и доступ", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(users_router)


@app.get("/health", tags=["service"])
def health():
    return {"status": "ok", "service": "user-service"}
