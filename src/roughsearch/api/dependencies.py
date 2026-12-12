from __future__ import annotations

from fastapi import Request

from roughsearch.core import Client


def get_service(request: Request) -> Client:
    return request.app.state.roughsearch
