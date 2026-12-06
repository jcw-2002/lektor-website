from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import sys
import time
from pathlib import Path

import sqlite_vec

from .build_kb import DEFAULT_DB_PATH, DEFAULT_DIM, DEFAULT_MODEL, DEFAULT_TIMEOUT, embed_texts, tokenize


def open_readonly(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    return conn


def read_meta(conn: sqlite3.Connection) -> dict[str, str]:
    return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}


def bm25_search(conn: sqlite3.Connection, query: str, top_k: int) -> list[sqlite3.Row]:
    tokens = tokenize(query)
    if not tokens:
        return []
    match_expr = " OR ".join(f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens)
    return conn.execute(
        "SELECT c.heading_path, c.anchor, a.url, bm25(chunks_fts) AS rank "
        "FROM chunks_fts "
        "JOIN chunks c ON c.id = chunks_fts.rowid "
        "JOIN articles a ON a.id = c.article_id "
        "WHERE chunks_fts MATCH ? "
        "ORDER BY rank LIMIT ?",
        (match_expr, top_k),
    ).fetchall()


def vector_search(
    conn: sqlite3.Connection,
    embedding: list[float],
    top_k: int,
) -> list[sqlite3.Row]:
    top_k = int(top_k)
    if top_k < 1:
        return []
    return conn.execute(
        "SELECT c.heading_path, c.anchor, a.url, v.distance "
        "FROM vec_chunks v "
        "JOIN chunks c ON c.id = v.rowid "
        "JOIN articles a ON a.id = c.article_id "
        "WHERE v.embedding MATCH ? AND k = ? "
        f"ORDER BY v.distance LIMIT {top_k}",
        (sqlite_vec.serialize_float32(embedding), top_k),
    ).fetchall()


def print_rows(title: str, rows: list[sqlite3.Row], key: str) -> None:
    print(f"\n=== {title} ===")
    if not rows:
        print("(no results)")
        return
    for index, row in enumerate(rows, 1):
        url = f"{row['url']}#{row['anchor']}" if row["anchor"] else row["url"]
        print(f"{index}. {key}={row[key]:.6f}  {row['heading_path']}")
        print(f"   {url}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线检索冒烟：BM25 与向量各取 Top-N")
    parser.add_argument("query", nargs="?", help="查询词")
    parser.add_argument("--query", dest="query_opt", help="查询词（另一种写法）")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--model", default=os.getenv("EMBEDDING_MODEL", DEFAULT_MODEL))
    parser.add_argument("--dim", type=int, default=int(os.getenv("EMBEDDING_DIM", str(DEFAULT_DIM))))
    parser.add_argument("--api-base", default=os.getenv("EMBEDDING_API_BASE", ""))
    parser.add_argument("--api-key", default=os.getenv("EMBEDDING_API_KEY", ""))
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    query = args.query_opt or args.query
    if not query:
        print("[error] 请提供 query", file=sys.stderr)
        return 2
    if not args.db.is_file():
        print(f"[error] 找不到 knowledge.db：{args.db}", file=sys.stderr)
        return 2

    conn = open_readonly(args.db)
    try:
        meta = read_meta(conn)
        model = meta.get("embedding_model", args.model)
        dim = int(meta.get("embedding_dim", str(args.dim)))

        start = time.perf_counter()
        bm25_rows = bm25_search(conn, query, args.top_k)
        bm25_ms = (time.perf_counter() - start) * 1000
        print(f"[query] {query}")
        print(f"[meta] model={model} dim={dim}")
        print_rows(f"BM25 Top-{args.top_k}（{bm25_ms:.1f}ms）", bm25_rows, "rank")

        if not args.api_base or not args.api_key:
            print("\n[warn] 跳过向量检索：缺少 EMBEDDING_API_BASE 或 EMBEDDING_API_KEY")
            return 0

        start = time.perf_counter()
        result = asyncio.run(
            embed_texts(
                [query],
                api_base=args.api_base,
                api_key=args.api_key,
                model=model,
                dim=dim,
                batch_size=1,
                timeout=args.timeout,
            )
        )
        embed_ms = (time.perf_counter() - start) * 1000

        start = time.perf_counter()
        rows = vector_search(conn, result.vectors[0], args.top_k)
        vec_ms = (time.perf_counter() - start) * 1000
        print_rows(
            f"Vector Top-{args.top_k}（embedding {embed_ms:.1f}ms + search {vec_ms:.1f}ms）",
            rows,
            "distance",
        )
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
