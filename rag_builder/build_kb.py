from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import httpx
import jieba
import sqlite_vec

from .chunker import MAX_CHARS, OVERLAP_CHARS, Chunk, chunk_article
from .parser import (
    DEFAULT_CONTENT_DIR,
    DEFAULT_MODELS_DIR,
    DEFAULT_SITE_URL,
    REPO_ROOT,
    Article,
    iter_articles,
)

DEFAULT_DB_PATH = REPO_ROOT / "knowledge.db"
DEFAULT_MODEL = "BAAI/bge-m3"
DEFAULT_DIM = 1024
DEFAULT_BATCH_SIZE = 16
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 5
SCHEMA_VERSION = "1"


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    texts: int
    requests: int
    batches: int


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    return conn


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (name,)
    ).fetchone()
    return row is not None


def read_meta(conn: sqlite3.Connection) -> dict[str, str]:
    if not table_exists(conn, "meta"):
        return {}
    return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}


def write_meta(conn: sqlite3.Connection, model: str, dim: int) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (SCHEMA_VERSION,),
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('embedding_model', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (model,),
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('embedding_dim', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(dim),),
    )


def init_schema(conn: sqlite3.Connection, model: str, dim: int, force: bool) -> bool:
    meta = read_meta(conn)
    mismatch = (
        meta.get("embedding_model", model) != model
        or meta.get("embedding_dim", str(dim)) != str(dim)
        or (not meta and table_exists(conn, "articles"))
    )
    full_rebuild = force or mismatch

    if full_rebuild:
        for name in ("vec_chunks", "chunks_fts", "chunks", "articles", "meta"):
            if table_exists(conn, name):
                conn.execute(f"DROP TABLE IF EXISTS {name}")
        if mismatch and not force:
            print(
                f"[info] 检测到 embedding 配置变化（{meta.get('embedding_model', '?')}/"
                f"{meta.get('embedding_dim', '?')} -> {model}/{dim}），执行全量重建",
                file=sys.stderr,
            )

    conn.execute(
        "CREATE TABLE IF NOT EXISTS articles ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "rel_path TEXT NOT NULL UNIQUE, "
        "url TEXT NOT NULL, "
        "title TEXT NOT NULL, "
        "category TEXT NOT NULL DEFAULT '', "
        "pub_date TEXT NOT NULL DEFAULT '', "
        "content_hash TEXT NOT NULL, "
        "updated_at TEXT NOT NULL"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chunks ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE, "
        "heading_path TEXT NOT NULL, "
        "anchor TEXT NOT NULL DEFAULT '', "
        "content TEXT NOT NULL, "
        "token_count INTEGER NOT NULL DEFAULT 0"
        ")"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_chunks_article_id ON chunks(article_id)"
    )
    conn.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts "
        "USING fts5(chunk_id UNINDEXED, segmented_text, tokenize='unicode61')"
    )
    conn.execute(
        f"CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks "
        f"USING vec0(embedding float[{dim}])"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    write_meta(conn, model, dim)
    return full_rebuild


def tokenize(text: str) -> list[str]:
    return [part.strip() for part in jieba.cut_for_search(text) if part.strip()]


def delete_article(conn: sqlite3.Connection, article_id: int) -> None:
    ids = [row["id"] for row in conn.execute("SELECT id FROM chunks WHERE article_id = ?", (article_id,))]
    if ids:
        placeholders = ",".join("?" for _ in ids)
        conn.execute(f"DELETE FROM chunks_fts WHERE rowid IN ({placeholders})", ids)
        conn.execute(f"DELETE FROM vec_chunks WHERE rowid IN ({placeholders})", ids)
    conn.execute("DELETE FROM chunks WHERE article_id = ?", (article_id,))
    conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))


def clear_all(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM chunks_fts")
    conn.execute("DELETE FROM vec_chunks")
    conn.execute("DELETE FROM chunks")
    conn.execute("DELETE FROM articles")


async def post_embeddings(
    client: httpx.AsyncClient,
    url: str,
    model: str,
    texts: Sequence[str],
) -> tuple[list[list[float]], int]:
    payload = {"model": model, "input": list(texts)}
    attempts = 0
    while True:
        attempts += 1
        try:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            data = response.json().get("data")
            if not isinstance(data, list):
                raise ValueError("Embedding 响应缺少 data 数组")
            ordered = sorted(data, key=lambda item: item.get("index", 0))
            vectors = [item["embedding"] for item in ordered]
            return vectors, attempts
        except (httpx.HTTPStatusError, httpx.RequestError, KeyError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            retryable = status in {408, 429} or (status is not None and status >= 500) or status is None
            if not retryable or attempts >= MAX_RETRIES:
                raise RuntimeError(f"Embedding API 调用失败（第 {attempts} 次）：{exc}") from exc
            delay = min(2 ** (attempts - 1), 16)
            print(
                f"[warn] Embedding 调用失败（{exc}），{delay}s 后重试 {attempts}/{MAX_RETRIES - 1}",
                file=sys.stderr,
            )
            await asyncio.sleep(delay)


async def embed_texts(
    texts: Sequence[str],
    *,
    api_base: str,
    api_key: str,
    model: str,
    dim: int,
    batch_size: int,
    timeout: float,
) -> EmbeddingResult:
    if not texts:
        return EmbeddingResult(vectors=[], texts=0, requests=0, batches=0)

    api_base = api_base.strip().strip('"').strip("'")
    api_key = api_key.strip().strip('"').strip("'")
    if api_key.lower().startswith("bearer "):
        api_key = api_key[7:].strip()
    if not api_base or not api_key:
        raise RuntimeError("缺少 EMBEDDING_API_BASE 或 EMBEDDING_API_KEY")

    url = f"{api_base.rstrip('/')}/embeddings"
    vectors: list[list[float]] = []
    requests = 0
    batches = 0
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    masked_key = f"{api_key[:6]}...{api_key[-4:]}" if len(api_key) > 12 else "***"
    print(f"[info] embedding api={url} model={model} dim={dim} key={masked_key}")
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        for start in range(0, len(texts), batch_size):
            batch = list(texts[start : start + batch_size])
            batch_vectors, batch_requests = await post_embeddings(client, url, model, batch)
            requests += batch_requests
            batches += 1
            for vector in batch_vectors:
                if len(vector) != dim:
                    raise RuntimeError(
                        f"Embedding 维度不匹配：期望 {dim}，实际 {len(vector)}（model={model}）"
                    )
                vectors.append([float(value) for value in vector])
    return EmbeddingResult(vectors=vectors, texts=len(texts), requests=requests, batches=batches)


def cleanup_sidecars(db_path: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            sidecar.unlink()


def finalize(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.commit()
        try:
            conn.execute("VACUUM")
        except sqlite3.DatabaseError as exc:
            print(f"[warn] VACUUM 跳过：{exc}", file=sys.stderr)
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.commit()
    finally:
        conn.close()
    cleanup_sidecars(db_path)


def build(args: argparse.Namespace) -> int:
    db_path: Path = args.db.resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = connect(db_path)
    try:
        full_rebuild = init_schema(conn, args.model, args.dim, args.force)
        articles = iter_articles(args.content, args.models, args.site_url)
        existing = {row["rel_path"]: row for row in conn.execute("SELECT * FROM articles")} if not full_rebuild else {}

        current_paths = {article.slug for article in articles}
        deleted_paths = sorted(set(existing) - current_paths)
        changed = [
            article
            for article in articles
            if full_rebuild
            or article.slug not in existing
            or existing[article.slug]["content_hash"] != article.content_hash
        ]
        unchanged = len(articles) - len(changed)

        pending: list[tuple[Article, list[Chunk]]] = []
        for article in changed:
            pending.append(
                (
                    article,
                    chunk_article(article, max_chars=args.max_chars, overlap=args.overlap),
                )
            )

        texts = [chunk.text for _, chunks in pending for chunk in chunks]
        result = asyncio.run(
            embed_texts(
                texts,
                api_base=args.api_base,
                api_key=args.api_key,
                model=args.model,
                dim=args.dim,
                batch_size=args.batch_size,
                timeout=args.timeout,
            )
        )

        vectors = iter(result.vectors)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with conn:
            if full_rebuild:
                clear_all(conn)
            for rel_path in deleted_paths:
                delete_article(conn, existing[rel_path]["id"])
            for article, chunks in pending:
                old = existing.get(article.slug)
                if old is not None:
                    delete_article(conn, old["id"])
                cur = conn.execute(
                    "INSERT INTO articles(rel_path, url, title, category, pub_date, content_hash, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?)",
                    (
                        article.slug,
                        article.url,
                        article.title,
                        article.category,
                        article.pub_date,
                        article.content_hash,
                        now,
                    ),
                )
                article_id = int(cur.lastrowid)
                for chunk in chunks:
                    tokens = tokenize(chunk.text)
                    cur = conn.execute(
                        "INSERT INTO chunks(article_id, heading_path, anchor, content, token_count) "
                        "VALUES(?, ?, ?, ?, ?)",
                        (article_id, chunk.heading_path, chunk.anchor, chunk.text, len(tokens)),
                    )
                    chunk_id = int(cur.lastrowid)
                    conn.execute(
                        "INSERT INTO chunks_fts(rowid, chunk_id, segmented_text) VALUES(?, ?, ?)",
                        (chunk_id, str(chunk_id), " ".join(tokens)),
                    )
                    vector = next(vectors)
                    conn.execute(
                        "INSERT INTO vec_chunks(rowid, embedding) VALUES(?, ?)",
                        (chunk_id, sqlite_vec.serialize_float32(vector)),
                    )
            write_meta(conn, args.model, args.dim)

        counts = {
            "articles": conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
            "chunks": conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
            "fts": conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0],
            "vec": conn.execute("SELECT COUNT(*) FROM vec_chunks").fetchone()[0],
        }
    finally:
        conn.close()

    finalize(db_path)

    print(f"[stat] articles total={len(articles)} changed={len(changed)} unchanged={unchanged} deleted={len(deleted_paths)}")
    print(f"[stat] embedding texts={result.texts} batches={result.batches} requests={result.requests}")
    print(f"[stat] db counts articles={counts['articles']} chunks={counts['chunks']} fts={counts['fts']} vec={counts['vec']}")
    print(f"[done] {db_path} ({db_path.stat().st_size} bytes)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="增量构建单文件 knowledge.db")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--content", type=Path, default=DEFAULT_CONTENT_DIR)
    parser.add_argument("--models", type=Path, default=DEFAULT_MODELS_DIR)
    parser.add_argument("--site-url", default=DEFAULT_SITE_URL)
    parser.add_argument("--model", default=os.getenv("EMBEDDING_MODEL", DEFAULT_MODEL))
    parser.add_argument("--dim", type=int, default=int(os.getenv("EMBEDDING_DIM", str(DEFAULT_DIM))))
    parser.add_argument("--api-base", default=os.getenv("EMBEDDING_API_BASE", ""))
    parser.add_argument("--api-key", default=os.getenv("EMBEDDING_API_KEY", ""))
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS)
    parser.add_argument("--overlap", type=int, default=OVERLAP_CHARS)
    parser.add_argument("--force", action="store_true", help="忽略增量状态，全量重建")
    args = parser.parse_args(argv)
    if args.batch_size < 1 or args.dim < 1:
        print("[error] --batch-size 和 --dim 必须为正整数", file=sys.stderr)
        return 2
    start = time.perf_counter()
    code = build(args)
    print(f"[time] elapsed={time.perf_counter() - start:.2f}s")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
