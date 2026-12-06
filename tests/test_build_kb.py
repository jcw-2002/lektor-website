from __future__ import annotations

import argparse
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rag_builder import build_kb
from rag_builder.parser import DEFAULT_MODELS_DIR


def make_args(db: Path, content: Path) -> argparse.Namespace:
    return argparse.Namespace(
        db=db,
        content=content,
        models=DEFAULT_MODELS_DIR,
        site_url="https://example.com",
        model="fake-model",
        dim=4,
        api_base="http://unused",
        api_key="unused",
        batch_size=4,
        timeout=1.0,
        max_chars=600,
        overlap=50,
        force=False,
    )


def write_article(path: Path, title: str, body: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "contents.lr").write_text(
        f"_model: section-page\n---\ntitle: {title}\n---\npub_date: 2026-01-01\n---\nbody:\n\n{body}\n",
        encoding="utf-8",
        newline="\n",
    )


class BuildKbTests(unittest.TestCase):
    def test_full_then_zero_call_then_incremental(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "content"
            program = content / "program"
            program.mkdir(parents=True)
            (program / "contents.lr").write_text(
                "_model: section\n---\ntitle: 编程\n", encoding="utf-8", newline="\n"
            )
            article_a = program / "a"
            article_b = program / "b"
            write_article(article_a, "文章A", "## 标题A\n\n内容A")
            write_article(article_b, "文章B", "## 标题B\n\n内容B")

            db = root / "knowledge.db"
            calls: list[int] = []

            async def fake_embed(texts, **kwargs):
                calls.append(len(texts))
                dim = kwargs["dim"]
                return build_kb.EmbeddingResult(
                    vectors=[[0.1] * dim for _ in texts],
                    texts=len(texts),
                    requests=1 if texts else 0,
                    batches=1 if texts else 0,
                )

            with patch.object(build_kb, "embed_texts", side_effect=fake_embed):
                self.assertEqual(build_kb.build(make_args(db, content)), 0)

            self.assertEqual(len(calls), 1)
            self.assertGreater(calls[0], 0)
            conn = build_kb.connect(db)
            try:
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                for table in ("articles", "chunks", "chunks_fts", "vec_chunks", "meta"):
                    self.assertTrue(build_kb.table_exists(conn, table), table)
                counts = {
                    name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                    for name in ("articles", "chunks", "chunks_fts", "vec_chunks")
                }
                self.assertEqual(counts["articles"], 2)
                self.assertEqual(counts["chunks"], counts["chunks_fts"])
                self.assertEqual(counts["chunks"], counts["vec_chunks"])
            finally:
                conn.close()
            for suffix in ("-wal", "-shm", "-journal"):
                self.assertFalse(Path(f"{db}{suffix}").exists())

            calls.clear()
            with patch.object(build_kb, "embed_texts", side_effect=fake_embed):
                self.assertEqual(build_kb.build(make_args(db, content)), 0)
            self.assertEqual(calls, [0])

            calls.clear()
            write_article(article_a, "文章A改", "## 标题A改\n\n内容A改")
            shutil.rmtree(article_b)
            with patch.object(build_kb, "embed_texts", side_effect=fake_embed):
                self.assertEqual(build_kb.build(make_args(db, content)), 0)
            self.assertEqual(len(calls), 1)
            self.assertGreater(calls[0], 0)

            conn = build_kb.connect(db)
            try:
                paths = {row["rel_path"] for row in conn.execute("SELECT rel_path FROM articles")}
                self.assertEqual(paths, {"program/a"})
                chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0], chunk_count
                )
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM vec_chunks").fetchone()[0], chunk_count
                )
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
