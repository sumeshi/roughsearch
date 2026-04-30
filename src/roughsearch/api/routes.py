from __future__ import annotations

import anyio
from fastapi import APIRouter, Depends, HTTPException, Response, status

from roughsearch.api.dependencies import get_service
from roughsearch.api.schemas import (
    BulkDocumentsIn,
    DocumentIn,
    DocumentListOut,
    DocumentOut,
    DocumentUpdateIn,
    OperationResponse,
    SearchQuery,
    SearchResponse,
    StatsResponse,
)
from roughsearch.core import RoughSearch

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/stats", response_model=StatsResponse)
async def stats(service: RoughSearch = Depends(get_service)) -> StatsResponse:
    return await anyio.to_thread.run_sync(service.stats)


@router.post("/documents", response_model=OperationResponse, status_code=status.HTTP_201_CREATED)
async def add_document(
    payload: DocumentIn,
    reindex: bool = False,
    service: RoughSearch = Depends(get_service),
) -> OperationResponse:
    data = payload.model_dump()
    await anyio.to_thread.run_sync(lambda: service.add_document(**data, reindex=reindex))
    return OperationResponse(count=1)


@router.post("/documents/bulk", response_model=OperationResponse, status_code=status.HTTP_201_CREATED)
async def add_documents_bulk(
    payload: BulkDocumentsIn,
    reindex: bool = False,
    service: RoughSearch = Depends(get_service),
) -> OperationResponse:
    count = await anyio.to_thread.run_sync(
        lambda: service.add_documents([doc.model_dump() for doc in payload.documents], reindex=reindex)
    )
    return OperationResponse(count=count)


@router.get("/documents", response_model=list[DocumentListOut])
async def list_documents(
    language: str | None = None,
    limit: int = 20,
    service: RoughSearch = Depends(get_service),
) -> list[DocumentListOut]:
    documents = await anyio.to_thread.run_sync(lambda: service.list_documents(language=language, limit=limit))
    return [DocumentListOut(**document) for document in documents]


@router.get("/documents/{doc_id}", response_model=DocumentOut)
async def get_document(doc_id: str, service: RoughSearch = Depends(get_service)) -> DocumentOut:
    document = await anyio.to_thread.run_sync(service.get_document, doc_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    return DocumentOut(**document)


@router.put("/documents/{doc_id}", response_model=OperationResponse)
async def update_document(
    doc_id: str,
    payload: DocumentUpdateIn,
    reindex: bool = False,
    service: RoughSearch = Depends(get_service),
) -> OperationResponse:
    existing = await anyio.to_thread.run_sync(service.get_document, doc_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="document not found")
    data = payload.model_dump()
    data["id"] = doc_id
    await anyio.to_thread.run_sync(lambda: service.add_document(**data, reindex=reindex))
    return OperationResponse(count=1)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: str, service: RoughSearch = Depends(get_service)) -> Response:
    deleted = await anyio.to_thread.run_sync(service.delete_document, doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="document not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/purge", response_model=OperationResponse)
async def purge(service: RoughSearch = Depends(get_service)) -> OperationResponse:
    count = await anyio.to_thread.run_sync(service.purge_deleted)
    return OperationResponse(count=count)


@router.post("/search", response_model=SearchResponse)
async def search(payload: SearchQuery, service: RoughSearch = Depends(get_service)) -> SearchResponse:
    return await anyio.to_thread.run_sync(service.search, payload)


@router.post("/reindex", response_model=OperationResponse)
async def reindex(service: RoughSearch = Depends(get_service)) -> OperationResponse:
    await anyio.to_thread.run_sync(service.reindex)
    return OperationResponse(detail="reindex completed")


@router.post("/optimize", response_model=OperationResponse)
async def optimize(service: RoughSearch = Depends(get_service)) -> OperationResponse:
    await anyio.to_thread.run_sync(service.optimize)
    return OperationResponse(detail="optimize completed")
