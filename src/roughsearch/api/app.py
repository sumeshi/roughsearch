from __future__ import annotations

from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from roughsearch.api.routes import router
from roughsearch.analyzers.ja_sudachi import _get_tokenizer
from roughsearch.core import Client, detect_language
from roughsearch.defaults import DEFAULT_LANGUAGE


def _make_lifespan(service: Client):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if service.language == "ja":
            limiter = anyio.to_thread.current_default_thread_limiter()
            async with anyio.create_task_group() as tg:
                for _ in range(limiter.total_tokens):
                    tg.start_soon(anyio.to_thread.run_sync, _get_tokenizer)
        yield
        service.close()

    return lifespan


def create_app(db_path: str, language: str | None = None) -> FastAPI:
    resolved_language = language or detect_language(db_path) or DEFAULT_LANGUAGE
    service = Client(db_path, language=resolved_language, create=False)
    app = FastAPI(title="roughsearch", version="0.1.0", lifespan=_make_lifespan(service))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.roughsearch = service
    app.include_router(router)
    return app
