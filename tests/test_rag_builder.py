from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from rag_builder import chunker
from rag_builder import parser


def make_article(body: str, title: str = "测试文章") -> parser.Article:
    return parser.Article(
        slug="program/test",
        title=title,
        category="",
        section="编程",
        pub_date="2026-01-01",
        author="jcw",
        summary="",
        model="section-page",
        url="https://example.com/program/test/",
        body=body,
        content_hash="test-hash",
    )


class ParserTests(unittest.TestCase):
    def test_split_fields_keeps_escaped_separator_then_restores_it(self) -> None:
        text = "title: T\n---\nbody:\n\n第一段\n----\n第二段\n"
        fields = parser.split_fields(text)
        self.assertEqual(fields["title"], "T")
        self.assertIn("----", fields["body"])
        self.assertIn("第一段\n---\n第二段", parser.normalize_markdown_body(fields["body"]))

    def test_code_fence_separator_is_not_restored(self) -> None:
        body = "```lr\n----\n```\n"
        self.assertIn("----", parser.normalize_markdown_body(body))

    def test_excluded_fields(self) -> None:
        self.assertTrue(parser.is_excluded({"_hidden": "yes"}))
        self.assertTrue(parser.is_excluded({"_discoverable": "no"}))
        self.assertTrue(parser.is_excluded({"draft": "true"}))
        self.assertTrue(parser.is_excluded({"published": "no"}))
        self.assertFalse(parser.is_excluded({"_hidden": "no", "_discoverable": "yes"}))

    def test_iter_articles_skips_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            content = Path(tmp) / "content"
            program = content / "program"
            program.mkdir(parents=True)
            (program / "contents.lr").write_text(
                "_model: section\n---\ntitle: 编程\n", encoding="utf-8", newline="\n"
            )
            ok = program / "ok"
            ok.mkdir()
            (ok / "contents.lr").write_text(
                "_model: section-page\n---\ntitle: OK\n---\npub_date: 2026-01-02\n---\nbody:\n\n"
                "## 标题\n\n正文\n",
                encoding="utf-8",
                newline="\n",
            )
            draft = program / "draft"
            draft.mkdir()
            (draft / "contents.lr").write_text(
                "_model: section-page\n---\ntitle: Draft\n---\ndraft: yes\n---\nbody:\n\n正文\n",
                encoding="utf-8",
                newline="\n",
            )

            articles = parser.iter_articles(content, parser.DEFAULT_MODELS_DIR, "https://example.com")
            self.assertEqual([article.slug for article in articles], ["program/ok"])
            self.assertEqual(articles[0].url, "https://example.com/program/ok/")

    def test_slug_override_is_relative_to_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            content = Path(tmp) / "content"
            program = content / "program"
            program.mkdir(parents=True)
            (program / "contents.lr").write_text(
                "_model: section\n---\ntitle: 编程\n", encoding="utf-8", newline="\n"
            )
            custom = program / "custom"
            custom.mkdir()
            (custom / "contents.lr").write_text(
                "_model: section-page\n---\ntitle: Custom\n---\n_slug: foo/bar\n---\nbody:\n\n正文\n",
                encoding="utf-8",
                newline="\n",
            )

            articles = parser.iter_articles(content, parser.DEFAULT_MODELS_DIR, "https://example.com")
            self.assertEqual([article.slug for article in articles], ["program/foo/bar"])
            self.assertEqual(articles[0].url, "https://example.com/program/foo/bar/")

    def test_content_hash_is_stable(self) -> None:
        first = parser.make_content_hash("标题", "分类", "2026-01-01", "正文")
        again = parser.make_content_hash("标题", "分类", "2026-01-01", "正文")
        changed = parser.make_content_hash("标题", "分类", "2026-01-01", "正文2")
        self.assertEqual(first, again)
        self.assertNotEqual(first, changed)


class ChunkerTests(unittest.TestCase):
    def test_code_fence_comments_are_not_headings(self) -> None:
        body = (
            "```bash\n# 顶层注释\n## 假标题\n~~~\n### 假三级\n```\n\n"
            "## 一、需求\n\n正文\n\n### 1. 结构\n\n细节\n"
        )
        chunks = chunker.chunk_article(make_article(body))
        paths = [chunk.heading_path for chunk in chunks]
        self.assertFalse(any("假标题" in path or "假三级" in path for path in paths))
        self.assertTrue({"yi-xu-qiu", "1-jie-gou"} <= {chunk.anchor for chunk in chunks})
        self.assertTrue(any(chunk.heading_path.endswith("> 一、需求 > 1. 结构") for chunk in chunks))

    def test_anchor_matches_frontend_rules(self) -> None:
        self.assertEqual(chunker.make_anchor("一、需求"), "yi-xu-qiu")
        self.assertEqual(
            chunker.make_anchor("三、索引范围：一个属性挂在 <main> 上"),
            "san-suo-yin-fan-wei-yi-ge-shu-xing-gua-zai-main-shang",
        )
        self.assertEqual(chunker.make_anchor("foo_bar"), "foo-bar")

    def test_chunk_text_prefix(self) -> None:
        chunks = chunker.chunk_article(make_article("## 一、需求\n\n正文内容"))
        self.assertTrue(chunks)
        self.assertEqual(chunks[0].text, "【测试文章】测试文章 > 一、需求\n正文内容")
        self.assertEqual(chunks[0].url, "https://example.com/program/test/#yi-xu-qiu")

    def test_long_content_keeps_overlap(self) -> None:
        content = "\n\n".join(f"第{i}段：" + "内容" * 100 for i in range(1, 5))
        pieces = chunker.split_long_content(content, max_chars=200, overlap=50, min_chars=20)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(pieces[1].startswith(pieces[0][-50:]))


if __name__ == "__main__":
    unittest.main()
