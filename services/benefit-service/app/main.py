from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import events
from .handlers import HANDLERS
from .routes import router
from .seed import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    consumer = events.start_consumer("benefit-service", HANDLERS)
    yield
    if consumer:
        consumer.stop()


app = FastAPI(title="benefit-service", description="Льготы, категории и проверка права на льготу",
              lifespan=lifespan)
app.include_router(router)


@app.get("/health", tags=["service"])
def health():
    return {"status": "ok", "service": "benefit-service"}
