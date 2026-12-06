from __future__ import annotations

import re

import aiosqlite
import jieba
import sqlite_vec

IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
EMPHASIS_RE = re.compile(r"[*`~]+")


def tokenize(text: str) -> list[str]:
    text = IMAGE_RE.sub("", text)
    text = LINK_RE.sub(r"\1", text)
    text = EMPHASIS_RE.sub("", text)
    return [token.strip() for token in jieba.cut_for_search(text) if token.strip()]


async def read_meta(conn: aiosqlite.Connection) -> dict[str, str]:
    try:
        rows = await conn.execute_fetchall("SELECT key, value FROM meta")
    except aiosqlite.OperationalError:
        return {}
    return {row[0]: row[1] for row in rows}


def _row_payload(row: aiosqlite.Row, key: str, value: float) -> dict[str, object]:
    anchor = row["anchor"] or ""
    return {
        key: round(float(value), 6),
        "heading_path": row["heading_path"],
        "anchor": anchor,
        "url": row["url"],
        "link": f"{row['url']}#{anchor}" if anchor else row["url"],
    }


async def bm25_search(conn: aiosqlite.Connection, query: str, top_k: int) -> list[dict[str, object]]:
    tokens = tokenize(query)
    if not tokens:
        return []
    match_expr = " OR ".join(f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens)
    rows = await conn.execute_fetchall(
        "SELECT c.heading_path, c.anchor, a.url, bm25(chunks_fts) AS rank "
        "FROM chunks_fts "
        "JOIN chunks c ON c.id = chunks_fts.rowid "
        "JOIN articles a ON a.id = c.article_id "
        "WHERE chunks_fts MATCH ? "
        "ORDER BY rank LIMIT ?",
        (match_expr, top_k),
    )
    return [_row_payload(row, "rank", row["rank"]) for row in rows]


async def vector_search(
    conn: aiosqlite.Connection,
    embedding: list[float],
    top_k: int,
) -> list[dict[str, object]]:
    rows = await conn.execute_fetchall(
        "SELECT c.heading_path, c.anchor, a.url, v.distance "
        "FROM vec_chunks v "
        "JOIN chunks c ON c.id = v.rowid "
        "JOIN articles a ON a.id = c.article_id "
        "WHERE v.embedding MATCH ? AND k = ? "
        f"ORDER BY v.distance LIMIT {top_k}",
        (sqlite_vec.serialize_float32(embedding), top_k),
    )
    return [_row_payload(row, "distance", row["distance"]) for row in rows]
