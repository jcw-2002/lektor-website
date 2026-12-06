from __future__ import annotations

import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from rag_builder import build_kb
from rag_builder.parser import DEFAULT_MODELS_DIR
from server.app import app


def build_db(db: Path, content: Path, body: str) -> None:
    program = content / "program"
    program.mkdir(parents=True, exist_ok=True)
    (program / "contents.lr").write_text(
        "_model: section\n---\ntitle: 编程\n", encoding="utf-8", newline="\n"
    )
    article = program / "demo"
    article.mkdir(parents=True, exist_ok=True)
    (article / "contents.lr").write_text(
        "_model: section-page\n---\ntitle: 检索测试\n---\nbody:\n\n" + body + "\n",
        encoding="utf-8",
        newline="\n",
    )

    async def fake_embed(texts, **kwargs):
        dim = kwargs["dim"]
        return build_kb.EmbeddingResult(
            vectors=[[0.1] * dim for _ in texts],
            texts=len(texts),
            requests=0,
            batches=0,
        )

    args = argparse.Namespace(
        db=db,
        content=content,
        models=DEFAULT_MODELS_DIR,
        site_url="https://example.com",
        model="fake-model",
        dim=4,
        api_base="",
        api_key="",
        batch_size=4,
        timeout=1.0,
        max_chars=600,
        overlap=50,
        force=False,
    )
    with patch.object(build_kb, "embed_texts", side_effect=fake_embed):
        build_kb.build(args)


class ServerTests(unittest.TestCase):
    def test_health_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "knowledge.db"
            build_db(db, root / "content", "## PJAX 坑\n\n搜索框在切页时不会被重建。")
            os.environ["KNOWLEDGE_DB"] = str(db)

            async def fake_embed_query(text, settings):
                return [0.1] * settings.dim

            try:
                with patch("server.app.embed_query", side_effect=fake_embed_query):
                    with TestClient(app) as client:
                        health = client.get("/health")
                        self.assertEqual(health.status_code, 200)
                        body = health.json()
                        self.assertEqual(body["status"], "ok")
                        self.assertEqual(body["db"]["articles"], 1)
                        self.assertGreaterEqual(body["db"]["chunks"], 1)

                        search = client.get("/debug/search", params={"q": "PJAX", "top_k": 5})
                        self.assertEqual(search.status_code, 200)
                        payload = search.json()
                        self.assertGreater(len(payload["bm25"]["results"]), 0)
                        self.assertGreater(len(payload["vector"]["results"]), 0)
                        self.assertIsNone(payload["vector"]["error"])
                        self.assertIn("link", payload["vector"]["results"][0])
            finally:
                os.environ.pop("KNOWLEDGE_DB", None)

    def test_hot_reload_by_mtime(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "knowledge.db"
            build_db(db, root / "content", "## PJAX 坑\n\n内容A")
            os.environ["KNOWLEDGE_DB"] = str(db)
            try:
                with TestClient(app) as client:
                    first = client.get("/health").json()["db"]
                    stat = os.stat(db)
                    os.utime(db, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
                    second = client.get("/health").json()["db"]
                    self.assertNotEqual(second["mtime_ns"], first["mtime_ns"])
            finally:
                os.environ.pop("KNOWLEDGE_DB", None)

    @unittest.skipIf(os.name == "nt", "Windows 不允许替换正在打开的文件，原子替换在 Linux 验证")
    def test_hot_reload_on_atomic_replace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "knowledge.db"
            build_db(db, root / "content", "## PJAX 坑\n\n内容A")
            os.environ["KNOWLEDGE_DB"] = str(db)

            try:
                with TestClient(app) as client:
                    first = client.get("/health").json()["db"]
                    tmp_db = root / "knowledge.db.tmp"
                    build_db(tmp_db, root / "content2", "## PJAX 新标题\n\n内容B")
                    os.replace(tmp_db, db)

                    second = client.get("/health").json()["db"]
                    self.assertTrue(
                        second["inode"] != first["inode"]
                        or second["mtime_ns"] != first["mtime_ns"]
                    )
            finally:
                os.environ.pop("KNOWLEDGE_DB", None)


if __name__ == "__main__":
    unittest.main()
