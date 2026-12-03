from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlmodel import SQLModel

from . import events, models  # noqa: F401  (models регистрирует таблицы)
from .db import engine
from .handlers import HANDLERS
from .routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    SQLModel.metadata.create_all(engine)
    consumer = events.start_consumer("card-service", HANDLERS)
    yield
    if consumer:
        consumer.stop()


app = FastAPI(title="card-service", description="Социальные карты и документы", lifespan=lifespan)
app.include_router(router)


@app.get("/health", tags=["service"])
def health():
    return {"status": "ok", "service": "card-service"}
