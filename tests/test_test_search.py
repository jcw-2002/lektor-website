from __future__ import annotations

import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rag_builder import build_kb, test_search
from rag_builder.parser import DEFAULT_MODELS_DIR


class TestSearchTests(unittest.TestCase):
    def test_bm25_or_and_vector_knn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "content"
            program = content / "program"
            program.mkdir(parents=True)
            (program / "contents.lr").write_text(
                "_model: section\n---\ntitle: 编程\n", encoding="utf-8", newline="\n"
            )
            article = program / "demo"
            article.mkdir()
            (article / "contents.lr").write_text(
                "_model: section-page\n---\ntitle: 检索测试\n---\nbody:\n\n"
                "## PJAX 坑\n\n搜索框在切页时不会被重建。\n",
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

            db = root / "knowledge.db"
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

            conn = test_search.open_readonly(db)
            try:
                bm25_rows = test_search.bm25_search(conn, "PJAX 搜索 坑", 5)
                self.assertGreater(len(bm25_rows), 0)
                vector_rows = test_search.vector_search(conn, [0.1] * 4, 5)
                self.assertGreater(len(vector_rows), 0)
                self.assertIn("distance", vector_rows[0].keys())
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
