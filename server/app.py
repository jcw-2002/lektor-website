from __future__ import annotations

import time
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

import jieba
from fastapi import FastAPI, Query, Request

from .db import DatabaseManager
from .embedding import embed_query
from .retrieval import bm25_search, read_meta, vector_search
from .settings import Settings


def current_rss_mb() -> float | None:
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 2)
    except OSError:
        pass
    try:
        import resource

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(rss / 1024, 2)
    except (ImportError, OSError):
        return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings.from_env()
    jieba.initialize()
    manager = DatabaseManager(settings.db_path)
    await manager.connection()
    app.state.settings = settings
    app.state.manager = manager
    yield
    await manager.close()


app = FastAPI(title="Blog AI Copilot Retrieval", lifespan=lifespan)


@app.get("/health")
async def health(request: Request) -> dict[str, Any]:
    manager: DatabaseManager = request.app.state.manager
    conn = await manager.connection()
    cursor = await conn.execute(
        "SELECT (SELECT COUNT(*) FROM articles), (SELECT COUNT(*) FROM chunks)"
    )
    row = await cursor.fetchone()
    identity = manager.identity_payload()
    return {
        "status": "ok",
        "db": {
            "path": str(manager.db_path),
            "articles": row[0] if row else 0,
            "chunks": row[1] if row else 0,
            **identity,
        },
        "rss_mb": current_rss_mb(),
    }


@app.get("/debug/search")
async def debug_search(
    request: Request,
    q: str = Query(..., min_length=1, description="查询词"),
    top_k: int = Query(5, ge=1, le=20, description="每路返回条数"),
) -> dict[str, Any]:
    manager: DatabaseManager = request.app.state.manager
    settings: Settings = request.app.state.settings
    conn = await manager.connection()

    meta = await read_meta(conn)
    effective_settings = replace(
        settings,
        model=meta.get("embedding_model", settings.model),
        dim=int(meta.get("embedding_dim", str(settings.dim))),
    )

    started = time.perf_counter()
    bm25_rows = await bm25_search(conn, q, top_k)
    bm25_ms = (time.perf_counter() - started) * 1000

    vector: dict[str, Any] = {
        "elapsed_ms": 0.0,
        "embedding_ms": 0.0,
        "search_ms": 0.0,
        "results": [],
        "error": None,
    }
    started = time.perf_counter()
    try:
        embed_started = time.perf_counter()
        embedding = await embed_query(q, effective_settings)
        vector["embedding_ms"] = (time.perf_counter() - embed_started) * 1000

        search_started = time.perf_counter()
        rows = await vector_search(conn, embedding, top_k)
        vector["search_ms"] = (time.perf_counter() - search_started) * 1000
        vector["results"] = rows
    except Exception as exc:
        vector["error"] = str(exc)
    vector["elapsed_ms"] = (time.perf_counter() - started) * 1000

    return {
        "query": q,
        "top_k": top_k,
        "db": manager.identity_payload(),
        "bm25": {
            "elapsed_ms": round(bm25_ms, 2),
            "results": bm25_rows,
        },
        "vector": vector,
    }
