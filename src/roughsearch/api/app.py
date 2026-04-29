from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from roughsearch.api.routes import router
from roughsearch.core import Client, detect_language
from roughsearch.defaults import DEFAULT_LANGUAGE


def create_app(db_path: str, language: str | None = None) -> FastAPI:
    app = FastAPI(title="roughsearch", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    resolved_language = language or detect_language(db_path) or DEFAULT_LANGUAGE
    app.state.roughsearch = Client(db_path, language=resolved_language, create=False)
    app.include_router(router)
    return app
