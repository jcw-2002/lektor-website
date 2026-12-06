from __future__ import annotations

import argparse
import hashlib
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .parser import (
    DEFAULT_CONTENT_DIR,
    DEFAULT_MODELS_DIR,
    DEFAULT_SITE_URL,
    Article,
    iter_articles,
    iter_fence_flags,
)

HEADING_RE = re.compile(r"^(#{2,3})[ \t]+(.+?)\s*$")
TRAILING_HASHES_RE = re.compile(r"\s+#+\s*$")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
EMPHASIS_RE = re.compile(r"[*`~]+")

MAX_CHARS = 600
OVERLAP_CHARS = 50
MIN_CHARS = 120


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    article_slug: str
    url: str
    title: str
    category: str
    section: str
    pub_date: str
    heading: str
    heading_path: str
    anchor: str
    level: int
    text: str
    content_hash: str
    char_count: int


@dataclass(frozen=True)
class _Section:
    heading: str
    heading_path: str
    anchor: str
    level: int
    content: str


def visible_heading_text(raw: str) -> str:
    text = IMAGE_RE.sub("", raw)
    text = LINK_RE.sub(r"\1", text)
    text = EMPHASIS_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def make_anchor(raw: str) -> str:
    from lektor.utils import slugify

    return slugify(visible_heading_text(raw))


def split_sections(body: str, title: str) -> list[_Section]:
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    flags = iter_fence_flags(lines)

    sections: list[_Section] = []
    buffer: list[str] = []
    h2 = ""
    h3 = ""
    heading = ""
    heading_path = title
    anchor = ""
    level = 0

    def emit() -> None:
        content = "\n".join(buffer).strip("\n")
        if content.strip():
            sections.append(
                _Section(
                    heading=heading,
                    heading_path=heading_path,
                    anchor=anchor,
                    level=level,
                    content=content,
                )
            )

    for line, in_fence in zip(lines, flags):
        match = None if in_fence else HEADING_RE.match(line)
        if match is None:
            buffer.append(line)
            continue

        emit()
        buffer = []
        level = len(match.group(1))
        heading = TRAILING_HASHES_RE.sub("", match.group(2)).strip()
        anchor = make_anchor(heading)
        if level == 2:
            h2 = heading
            h3 = ""
        else:
            h3 = heading
        parts = [title]
        if h2:
            parts.append(h2)
        if h3:
            parts.append(h3)
        heading_path = " > ".join(parts)

    emit()
    return sections


def _paragraph_units(content: str, max_chars: int, overlap: int) -> list[str]:
    units: list[str] = []
    for paragraph in re.split(r"\n\s*\n", content.strip("\n")):
        paragraph = paragraph.strip("\n")
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            units.append(paragraph)
            continue

        buffer: list[str] = []
        for line in paragraph.split("\n"):
            if len(line) <= max_chars:
                if buffer and sum(len(part) + 1 for part in buffer) + len(line) > max_chars:
                    units.append("\n".join(buffer))
                    buffer = []
                buffer.append(line)
                continue

            if buffer:
                units.append("\n".join(buffer))
                buffer = []
            start = 0
            while start < len(line):
                end = min(start + max_chars, len(line))
                units.append(line[start:end])
                if end >= len(line):
                    break
                start = max(end - overlap, start + 1)
        if buffer:
            units.append("\n".join(buffer))
    return units


def split_long_content(
    content: str,
    max_chars: int = MAX_CHARS,
    overlap: int = OVERLAP_CHARS,
    min_chars: int = MIN_CHARS,
) -> list[str]:
    if len(content) <= max_chars:
        return [content]

    units = _paragraph_units(content, max_chars, overlap)
    limit = max_chars + overlap
    pieces: list[str] = []
    current = ""
    for unit in units:
        if not current:
            current = unit
            continue
        candidate = f"{current}\n\n{unit}"
        if len(candidate) <= limit:
            current = candidate
            continue

        pieces.append(current)
        tail = current[-overlap:] if overlap else ""
        current = f"{tail}\n{unit}" if tail else unit
    if current:
        pieces.append(current)

    merged: list[str] = []
    for piece in pieces:
        if merged and len(merged[-1]) < min_chars and len(merged[-1]) + len(piece) + 2 <= limit:
            merged[-1] = f"{merged[-1]}\n\n{piece}"
        else:
            merged.append(piece)

    if (
        len(merged) >= 2
        and len(merged[-1]) < min_chars
        and len(merged[-2]) + len(merged[-1]) + 2 <= limit
    ):
        merged[-2] = f"{merged[-2]}\n\n{merged.pop()}"

    return merged


def chunk_article(
    article: Article,
    max_chars: int = MAX_CHARS,
    overlap: int = OVERLAP_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in split_sections(article.body, article.title):
        pieces = split_long_content(section.content, max_chars=max_chars, overlap=overlap)
        for index, piece in enumerate(pieces):
            text = f"【{article.title}】{section.heading_path}\n{piece}"
            chunk_id = hashlib.sha256(
                f"{article.url}|{section.heading_path}|{section.anchor}|{index}|{piece}".encode(
                    "utf-8"
                )
            ).hexdigest()[:16]
            chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    article_slug=article.slug,
                    url=f"{article.url}#{section.anchor}" if section.anchor else article.url,
                    title=article.title,
                    category=article.category,
                    section=article.section,
                    pub_date=article.pub_date,
                    heading=section.heading,
                    heading_path=section.heading_path,
                    anchor=section.anchor,
                    level=section.level,
                    text=text,
                    content_hash=article.content_hash,
                    char_count=len(piece),
                )
            )
    return chunks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="预览 Lektor 文章的切分结果")
    parser.add_argument("--sample", type=int, default=0, help="随机抽取文章数，0 表示不随机")
    parser.add_argument("--slug", action="append", default=[], help="指定文章 slug，可重复")
    parser.add_argument("--seed", type=int, default=0, help="随机抽样种子")
    parser.add_argument("--content", type=Path, default=DEFAULT_CONTENT_DIR)
    parser.add_argument("--models", type=Path, default=DEFAULT_MODELS_DIR)
    parser.add_argument("--site-url", default=DEFAULT_SITE_URL)
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS)
    parser.add_argument("--overlap", type=int, default=OVERLAP_CHARS)
    args = parser.parse_args(argv)

    articles = iter_articles(args.content, args.models, args.site_url)
    if not articles:
        print("[error] 没有解析到文章", file=sys.stderr)
        return 1

    if args.slug:
        wanted = set(args.slug)
        selected = [article for article in articles if article.slug in wanted]
        missing = wanted - {article.slug for article in selected}
        for slug in sorted(missing):
            print(f"[warn] 未找到 slug: {slug}", file=sys.stderr)
    elif args.sample > 0:
        count = min(args.sample, len(articles))
        selected = random.Random(args.seed).sample(articles, count)
    else:
        selected = articles[:1]

    for article in selected:
        print("=" * 78)
        print(f"文章: {article.title}")
        print(f"Slug: {article.slug}    URL: {article.url}")
        print(f"日期: {article.pub_date or '未标注'}    分类: {article.category or '未分类'}")
        print(f"Hash: {article.content_hash}")
        chunks = chunk_article(article, max_chars=args.max_chars, overlap=args.overlap)
        print(f"切片: {len(chunks)} 个")
        for index, chunk in enumerate(chunks, 1):
            preview = chunk.text.split("\n", 1)[-1]
            preview = re.sub(r"\s+", " ", preview)[:120]
            print("-" * 78)
            print(f"[{index:02d}] 字数={chunk.char_count} 层级={chunk.level} Anchor={chunk.anchor or '-'}")
            print(f"     Heading: {chunk.heading_path}")
            print(f"     URL:     {chunk.url}")
            print(f"     Preview: {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
