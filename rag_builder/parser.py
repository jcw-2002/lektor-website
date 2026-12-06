from __future__ import annotations

import configparser
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
DEFAULT_CONTENT_DIR: Path = REPO_ROOT / "content"
DEFAULT_MODELS_DIR: Path = REPO_ROOT / "models"
DEFAULT_SITE_URL: str = "https://wanjc.top"

FIELD_SEPARATOR_RE = re.compile(r"^---\r?$")
ESCAPED_SEPARATOR_RE = re.compile(r"^----\r?$")
FLOW_FIELD_SEPARATOR_RE = re.compile(r"^-{4,}\r?$")
BLOCK_HEADER_RE = re.compile(r"^####\s+(.+?)\s+####$")
FIELD_KEY_RE = re.compile(r"^([A-Za-z_][\w\-]*)\s*:(.*)$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
HTML_TAG_RE = re.compile(
    r"</?(?:div|span|p|br|hr|img|a|ul|ol|li|table|thead|tbody|tr|td|th|"
    r"iframe|script|style|center|figure|figcaption|blockquote|h[1-6])\b[^>\n]{0,300}>",
    re.I,
)

ARTICLE_MODELS: tuple[str, ...] = ("section-page", "blog-post")
TEXT_BLOCK_NAMES = {"text-block", "text block", "textblock"}
TRUE_VALUES = {"yes", "true", "1"}
FALSE_VALUES = {"no", "false", "0"}


@dataclass(frozen=True)
class Article:
    slug: str
    title: str
    category: str
    section: str
    pub_date: str
    author: str
    summary: str
    model: str
    url: str
    body: str
    content_hash: str


def read_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def split_fields(
    text: str,
    separator_re: re.Pattern[str] = FIELD_SEPARATOR_RE,
    separator_literal: str = "---",
) -> dict[str, str]:
    segments: list[list[str]] = [[]]
    for line in text.split("\n"):
        if separator_re.match(line):
            segments.append([])
        else:
            segments[-1].append(line)

    values: dict[str, list[str]] = {}
    last_key: str | None = None
    for segment in segments:
        while segment and not segment[0].strip():
            segment.pop(0)
        if not segment:
            continue
        match = FIELD_KEY_RE.match(segment[0])
        if match is None:
            if last_key is not None:
                values[last_key].append(separator_literal)
                values[last_key].extend(segment)
            continue
        key = match.group(1)
        inline = match.group(2)
        values[key] = ([inline.strip()] if inline.strip() else []) + segment[1:]
        last_key = key

    return {key: "\n".join(lines).strip("\n") for key, lines in values.items()}


def iter_fence_flags(lines: list[str]) -> list[bool]:
    flags: list[bool] = []
    fence: str | None = None
    for line in lines:
        flags.append(fence is not None)
        match = FENCE_RE.match(line)
        if match is None:
            continue
        marker = match.group(1)[0]
        if fence is None:
            fence = marker
        elif fence == marker:
            fence = None
    return flags


def strip_html_outside_code(text: str) -> str:
    lines = text.split("\n")
    flags = iter_fence_flags(lines)
    output: list[str] = []
    for line, in_fence in zip(lines, flags):
        output.append(line if in_fence else HTML_TAG_RE.sub("", line))
    return "\n".join(output)


def normalize_markdown_body(raw: str, *, restore_escaped: bool = True) -> str:
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if restore_escaped:
        flags = iter_fence_flags(lines)
        lines = [
            "---" if not in_fence and line.strip() == "----" else line
            for line, in_fence in zip(lines, flags)
        ]
    text = "\n".join(lines)
    text = re.sub(r"\s+:(?:ref|ext|class|r|sourcecode|js-[\w-]+)\]", "]", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = strip_html_outside_code(text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n")


def extract_flow_text(raw: str) -> str:
    blocks: list[tuple[str, list[str]]] = []
    current_name: str | None = None
    buffer: list[str] = []

    for line in raw.split("\n"):
        match = BLOCK_HEADER_RE.match(line.strip())
        if match is not None:
            if current_name is not None:
                blocks.append((current_name, buffer))
            current_name = match.group(1).strip().lower()
            buffer = []
        else:
            buffer.append(line)
    if current_name is not None:
        blocks.append((current_name, buffer))

    parts: list[str] = []
    for name, lines in blocks:
        if name not in TEXT_BLOCK_NAMES:
            continue
        fields = split_fields(
            "\n".join(lines),
            separator_re=FLOW_FIELD_SEPARATOR_RE,
            separator_literal="----",
        )
        text = normalize_markdown_body(fields.get("text", ""), restore_escaped=False)
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def load_models(models_dir: Path) -> dict[str, dict[str, Any]]:
    models: dict[str, dict[str, Any]] = {}
    if not models_dir.is_dir():
        return models

    for ini_path in sorted(models_dir.glob("*.ini")):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(read_text(ini_path), source=str(ini_path))
        except (configparser.Error, OSError) as exc:
            print(f"[warn] 跳过模型 {ini_path.name}: {exc}", file=sys.stderr)
            continue
        fields = {
            section.split(".", 1)[1]: parser.get(section, "type", fallback="string").strip()
            for section in parser.sections()
            if section.startswith("fields.")
        }
        models[ini_path.stem] = {
            "fields": fields,
            "children": parser.get("children", "model", fallback="").strip(),
            "slug_format": parser.get("children", "slug_format", fallback="").strip(),
        }
    return models


def normalize_date(raw: str) -> str:
    match = DATE_RE.match(raw.strip().replace("/", "-"))
    if match is None:
        return raw.strip()
    year, month, day = (int(part) for part in match.groups())
    return f"{year:04d}-{month:02d}-{day:02d}"


def is_excluded(fields: dict[str, str]) -> bool:
    for key in ("_hidden", "draft", "_draft"):
        if fields.get(key, "").strip().lower() in TRUE_VALUES:
            return True
    if fields.get("_discoverable", "").strip().lower() in FALSE_VALUES:
        return True
    if fields.get("published", "").strip().lower() in FALSE_VALUES:
        return True
    return False


def plain_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def section_label(dir_name: str, fields: dict[str, str]) -> str:
    return plain_text(fields.get("title", "") or fields.get("name", "")) or dir_name


def iter_records(
    directory: Path,
    inherited_model: str,
    parent_model: str,
    rel_parts: tuple[str, ...],
    models: dict[str, dict[str, Any]],
    records: list[dict[str, Any]],
) -> None:
    contents = directory / "contents.lr"
    model_id = inherited_model
    if contents.is_file():
        fields = split_fields(read_text(contents))
        own_model = fields.get("_model", "").strip()
        if own_model:
            model_id = own_model
        records.append(
            {
                "dir": directory,
                "rel_parts": rel_parts,
                "model": model_id,
                "parent_model": parent_model,
                "fields": fields,
            }
        )

    children_model = models.get(model_id, {}).get("children", "")
    for child in sorted(directory.iterdir()):
        if not child.is_dir() or child.name.startswith(("_", ".")):
            continue
        iter_records(child, children_model, model_id, rel_parts + (child.name,), models, records)


def collect_section_titles(records: list[dict[str, Any]]) -> dict[str, str]:
    titles: dict[str, str] = {}
    for record in records:
        parts: tuple[str, ...] = record["rel_parts"]
        if len(parts) != 1 or parts[0] in titles:
            continue
        titles[parts[0]] = section_label(parts[0], record["fields"])
    return titles


def slug_from_format(
    slug_format: str,
    fields: dict[str, str],
    default_id: str,
    pub_date: str,
) -> str:
    if "pub_date.year" in slug_format and "pub_date.month" in slug_format:
        match = re.match(r"^(\d{4})-(\d{1,2})", pub_date)
        if match is not None:
            return f"{int(match.group(1))}/{int(match.group(2))}/{default_id}"
    return default_id


def make_content_hash(title: str, category: str, pub_date: str, body: str) -> str:
    payload = f"{title}\n{category}\n{pub_date}\n{body}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_article(
    record: dict[str, Any],
    models: dict[str, dict[str, Any]],
    section_titles: dict[str, str],
    site_url: str,
) -> Article | None:
    fields: dict[str, str] = record["fields"]
    model_id: str = record["model"]
    rel_parts: tuple[str, ...] = record["rel_parts"]
    if model_id not in ARTICLE_MODELS or is_excluded(fields):
        return None

    title = plain_text(fields.get("title", ""))
    if not title:
        return None

    body_type = models.get(model_id, {}).get("fields", {}).get("body", "flow")
    raw_body = fields.get("body", "")
    body = extract_flow_text(raw_body) if body_type == "flow" else normalize_markdown_body(raw_body)
    if not body.strip():
        return None

    parent_parts = rel_parts[:-1]
    default_id = rel_parts[-1]
    override = fields.get("_slug", "").strip().strip("/")
    if override:
        slug_parts = parent_parts + tuple(override.split("/"))
    else:
        slug_format = models.get(record["parent_model"], {}).get("slug_format", "")
        pub_date = normalize_date(fields.get("pub_date", ""))
        generated = slug_from_format(slug_format, fields, default_id, pub_date)
        slug_parts = parent_parts + tuple(part for part in generated.split("/") if part)

    slug = "/".join(part for part in slug_parts if part)
    url = f"{site_url.rstrip('/')}/{slug}/" if slug else f"{site_url.rstrip('/')}/"
    category = fields.get("category", "").strip()
    pub_date = normalize_date(fields.get("pub_date", ""))

    return Article(
        slug=slug,
        title=title,
        category=category,
        section=section_titles.get(rel_parts[0], rel_parts[0]),
        pub_date=pub_date,
        author=fields.get("author", "").strip(),
        summary=plain_text(fields.get("summary", "")),
        model=model_id,
        url=url,
        body=body,
        content_hash=make_content_hash(title, category, pub_date, body),
    )


def iter_articles(
    content_dir: Path = DEFAULT_CONTENT_DIR,
    models_dir: Path = DEFAULT_MODELS_DIR,
    site_url: str = DEFAULT_SITE_URL,
) -> list[Article]:
    content_dir = content_dir.resolve()
    models = load_models(models_dir.resolve())
    records: list[dict[str, Any]] = []
    iter_records(content_dir, "", "", (), models, records)
    section_titles = collect_section_titles(records)

    articles: list[Article] = []
    for record in records:
        article = build_article(record, models, section_titles, site_url)
        if article is not None:
            articles.append(article)
    return articles
