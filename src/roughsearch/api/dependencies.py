from __future__ import annotations

from fastapi import Request

from roughsearch.core import RoughSearch


def get_service(request: Request) -> RoughSearch:
    return request.app.state.roughsearch
