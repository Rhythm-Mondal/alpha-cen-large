from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .routers import files, health, uploads
from .storage import get_storage_adapter


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    get_storage_adapter().ensure_ready()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title="Alpha Cen Large API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health.router)
    application.include_router(uploads.router, prefix="/api/v1")
    application.include_router(files.router, prefix="/api/v1")
    return application


app = create_app()
