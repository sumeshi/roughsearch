from __future__ import annotations

from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from roughsearch.analyzers.ja_sudachi import _get_tokenizer
from roughsearch.api.routes import router
from roughsearch.core import Client, detect_language, package_version
from roughsearch.defaults import DEFAULT_LANGUAGE


def _make_lifespan(service: Client):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            if service.language == "ja":
                # Warm the shared dictionary once. Each worker creates its own
                # tokenizer on demand, even with an unlimited thread pool.
                await anyio.to_thread.run_sync(_get_tokenizer)
            yield
        finally:
            service.close()

    return lifespan


def create_app(db_path: str, language: str | None = None) -> FastAPI:
    resolved_language = language or detect_language(db_path) or DEFAULT_LANGUAGE
    service = Client(db_path, language=resolved_language, create=False)
    app = FastAPI(title="roughsearch", version=package_version(), lifespan=_make_lifespan(service))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.roughsearch = service
    app.include_router(router)
    return app
