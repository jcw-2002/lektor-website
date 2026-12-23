#!/usr/bin/env python3
"""本地压缩并加密隐私照片。

流程：
  1. 自动压缩 private_src/ 中未压缩的大图、去除 EXIF，校验压缩结果可正常打开后
     删除原图（同格式覆盖，或转成 webp/jpg 并删除原文件）。
  2. 读取 private_config.json 与 private_src/，把密文输出到 assets/private/：
       - manifests/<index_hash>.json.enc：每组相册的加密清单
       - blobs/<uuid>.enc：每张照片的独立密文

加密格式：[16B salt][12B iv][AES-GCM ciphertext + 16B tag]
密钥派生：PBKDF2-HMAC-SHA256，100000 次迭代，256-bit 密钥。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import mimetypes
import os
import shutil
import sys
import uuid
from pathlib import Path, PurePosixPath

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
except ImportError:
    print("缺少 cryptography，请先执行: pip install cryptography", file=sys.stderr)
    sys.exit(1)

try:
    from PIL import Image, ImageOps

    PILLOW_AVAILABLE = True
except ImportError:
    Image = ImageOps = None
    PILLOW_AVAILABLE = False
else:
    # 可选：安装 pillow-heif 后即可识别并转换苹果 HEIC/HEIF 原图；未安装时安全跳过压缩/删除
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:
        pass
    RESAMPLE = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "private_config.json"
DEFAULT_OUTPUT = ROOT / "assets" / "private"
CACHE_FILE = ROOT / ".private_cache.json"

# 前端 private-gallery.js 中的 APP_PREFIX 必须与此保持一致
APP_PREFIX = "lektor-private-gallery:v1:"
PBKDF2_ITERATIONS = 100_000
SALT_SIZE = 16
IV_SIZE = 12
IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif", ".avif", ".tif", ".tiff"}
# HEIF/HEIC 仅在安装了 pillow-heif 时 Pillow 才能打开并进入压缩流程
SUPPORTED_COMPRESS_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "HEIF", "HEIC"}
TARGETS = {
    "webp": {"pillow": "WEBP", "ext": ".webp", "mime": "image/webp"},
    "jpg": {"pillow": "JPEG", "ext": ".jpg", "mime": "image/jpeg"},
}
MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".avif": "image/avif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
DEFAULT_OPTIONS = {"compress": True, "format": "webp", "max_side": 2560, "jpeg_quality": 85}


def index_hash(password: str) -> str:
    digest = hashlib.sha256((APP_PREFIX + password).encode("utf-8")).hexdigest()
    return digest[:32]


def derive_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt_bytes(data: bytes, password: str) -> bytes:
    salt = os.urandom(SALT_SIZE)
    iv = os.urandom(IV_SIZE)
    ciphertext = AESGCM(derive_key(password, salt)).encrypt(iv, data, None)
    return salt + iv + ciphertext


def write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_config(config_path: Path) -> tuple[dict, list[dict]]:
    if not config_path.exists():
        raise SystemExit(f"配置文件不存在: {config_path}，请先复制 private_config.example.json")

    raw = json.loads(config_path.read_text(encoding="utf-8-sig"))
    opts_in = raw.get("options") or {}
    raw_format = str(opts_in.get("format", DEFAULT_OPTIONS["format"])).lower()
    if raw_format in ("jpg", "jpeg"):
        target_format = "jpg"
    elif raw_format == "webp":
        target_format = "webp"
    else:
        raise SystemExit("options.format 仅支持 webp、jpg 或 jpeg")

    # 兼容旧配置中的 process 字段：未写 compress 时沿用 process
    compress_enabled = opts_in.get("compress", opts_in.get("process", DEFAULT_OPTIONS["compress"]))
    options = {
        "compress": bool(compress_enabled),
        "format": target_format,
        "max_side": int(opts_in.get("max_side", DEFAULT_OPTIONS["max_side"])),
        "jpeg_quality": int(opts_in.get("jpeg_quality", DEFAULT_OPTIONS["jpeg_quality"])),
    }
    if options["max_side"] < 0 or not 1 <= options["jpeg_quality"] <= 100:
        raise SystemExit("options 配置无效：max_side 需 >= 0，jpeg_quality 需在 1~100")

    groups_in = raw.get("groups")
    if not isinstance(groups_in, list) or not groups_in:
        raise SystemExit("private_config.json 需要非空的 groups 数组")

    groups = []
    seen_hashes: set[str] = set()
    for idx, item in enumerate(groups_in):
        if not isinstance(item, dict):
            raise SystemExit(f"groups[{idx}] 必须是对象")
        password = item.get("password")
        if not isinstance(password, str) or not password or password == "CHANGE_ME_STRONG_PASSWORD":
            raise SystemExit(f"groups[{idx}] 未设置有效 password")
        src = item.get("dir")
        if not isinstance(src, str) or not src:
            raise SystemExit(f"groups[{idx}] 缺少 dir")
        src_path = Path(src)
        if not src_path.is_absolute():
            src_path = ROOT / src_path
        src_path = src_path.resolve()
        if not src_path.is_dir():
            raise SystemExit(f"groups[{idx}] 的照片目录不存在: {src_path}")
        captions = item.get("captions") or {}
        if not isinstance(captions, dict):
            raise SystemExit(f"groups[{idx}].captions 必须是对象")

        ghash = index_hash(password)
        if ghash in seen_hashes:
            raise SystemExit(f"groups[{idx}] 与前面的分组使用了相同密码，请为每组设置不同密码")
        seen_hashes.add(ghash)
        groups.append({
            "name": str(item.get("name") or item.get("dir")),
            "password": password,
            "hash": ghash,
            "src": src_path,
            "captions": {str(k): str(v) for k, v in captions.items() if v is not None},
        })
    return options, groups


def guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MIME_BY_EXT:
        return MIME_BY_EXT[ext]
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def collect_images(src_dir: Path) -> list[Path]:
    images = []
    for path in sorted(src_dir.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() in IMAGE_EXTS:
            images.append(path)
        else:
            print(f"[warn] 忽略非图片文件: {path}", file=sys.stderr)
    images.sort(key=lambda p: p.relative_to(src_dir).as_posix())
    return images


def inspect_image(path: Path) -> tuple[bytes, str, int | None, int | None]:
    """只读取尺寸与 MIME 用于清单，不再对图片做二次有损压缩。"""
    raw = path.read_bytes()
    mime = guess_mime(path)
    width = height = None
    if PILLOW_AVAILABLE:
        try:
            with Image.open(io.BytesIO(raw)) as im:
                width, height = im.size
                mime = Image.MIME.get(im.format) or mime
        except Exception:
            pass
    return raw, mime, width, height


def validate_image_bytes(data: bytes, expected_format: str) -> None:
    with Image.open(io.BytesIO(data)) as im:
        if im.format != expected_format:
            raise ValueError(f"压缩结果格式异常: {im.format} != {expected_format}")
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        im.load()


def validate_image_file(path: Path, expected_format: str) -> None:
    with Image.open(path) as im:
        if im.format != expected_format:
            raise ValueError(f"压缩结果格式异常: {im.format} != {expected_format}")
        im.verify()
    with Image.open(path) as im:
        im.load()


def encode_image(im, target_format: str, options: dict) -> tuple[bytes, str]:
    buf = io.BytesIO()
    quality = options["jpeg_quality"]
    if target_format == "JPEG":
        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        if has_alpha:
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        elif im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
        return buf.getvalue(), "image/jpeg"

    if im.mode not in ("RGB", "RGBA"):
        if im.mode == "P" and "transparency" in im.info:
            im = im.convert("RGBA")
        elif "A" in im.getbands():
            im = im.convert("RGBA")
        else:
            im = im.convert("RGB")
    im.save(buf, "WEBP", quality=quality, method=4)
    return buf.getvalue(), "image/webp"


def plan_compression(path: Path, options: dict) -> dict:
    """分析单张图片是否需要压缩；不写入磁盘、不删除原图。"""
    target = TARGETS[options["format"]]
    target_format = target["pillow"]
    original_size = path.stat().st_size

    try:
        with Image.open(path) as im:
            width, height = im.size
            orig_format = im.format
            if getattr(im, "is_animated", False):
                return {"action": "skip", "reason": "animated", "path": path}
            if orig_format not in SUPPORTED_COMPRESS_FORMATS:
                return {
                    "action": "skip",
                    "reason": "unsupported-format",
                    "path": path,
                    "format": orig_format,
                }
            within_limit = options["max_side"] <= 0 or max(width, height) <= options["max_side"]
            if orig_format == target_format and within_limit:
                return {"action": "skip", "reason": "already-ok", "path": path}

            processed = ImageOps.exif_transpose(im)
            if options["max_side"] > 0 and max(processed.size) > options["max_side"]:
                processed.thumbnail((options["max_side"], options["max_side"]), RESAMPLE)
            out_bytes, mime = encode_image(processed, target_format, options)
            out_width, out_height = processed.size
    except Exception as exc:
        return {"action": "skip", "reason": "unrecognized", "path": path, "error": str(exc)}

    try:
        validate_image_bytes(out_bytes, target_format)
    except Exception as exc:
        return {"action": "skip", "reason": "invalid-output", "path": path, "error": str(exc)}

    # 压缩后反而更大或没变小：保留原文件，避免画质/体积双重损失
    if len(out_bytes) >= original_size:
        return {
            "action": "keep",
            "path": path,
            "original_size": original_size,
            "new_size": len(out_bytes),
        }

    out_path = path.with_suffix(target["ext"])
    same_path = os.path.normcase(str(out_path.resolve())) == os.path.normcase(str(path.resolve()))
    if not same_path and out_path.exists():
        return {"action": "conflict", "path": path, "target": out_path}

    return {
        "action": "write",
        "path": path,
        "target": out_path,
        "same_path": same_path,
        "bytes": out_bytes,
        "original_size": original_size,
        "new_size": len(out_bytes),
        "width": out_width,
        "height": out_height,
        "mime": mime,
        "format": target_format,
    }


def apply_compression(plan: dict) -> Path:
    """写入压缩结果，校验可正常打开后再删除原图（同路径场景为原子替换）。"""
    src = plan["path"]
    dst = plan["target"]
    fmt = plan["format"]
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        tmp.write_bytes(plan["bytes"])
        validate_image_file(tmp, fmt)
        if plan["same_path"]:
            os.replace(tmp, dst)
            validate_image_file(dst, fmt)
            return dst

        os.replace(tmp, dst)
        try:
            validate_image_file(dst, fmt)
        except Exception:
            try:
                dst.unlink()
            except OSError:
                pass
            raise
        # 新压缩文件已写入并校验通过，才删除未压缩原图
        src.unlink()
        return dst
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def resolve_caption(captions: dict, rel: str) -> str | None:
    """优先精确匹配；兼容压缩后扩展名变化，例如键 photo.png 可匹配 photo.webp。"""
    if rel in captions:
        return captions[rel]
    target = PurePosixPath(rel)
    matches = []
    for key, value in captions.items():
        kp = PurePosixPath(key.replace("\\", "/"))
        if kp.parent == target.parent and kp.stem == target.stem:
            matches.append(value)
    return matches[0] if len(matches) == 1 else None


def compression_signature(options: dict) -> str:
    relevant = {
        "compress": options["compress"],
        "format": options["format"],
        "max_side": options["max_side"],
        "jpeg_quality": options["jpeg_quality"],
    }
    raw = json.dumps(relevant, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def source_cache_key(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def load_kept_cache(cache_raw: dict, options: dict) -> dict:
    compression = cache_raw.get("compression")
    if not isinstance(compression, dict):
        return {}
    if compression.get("options") != compression_signature(options):
        return {}
    kept = compression.get("kept")
    return kept if isinstance(kept, dict) else {}


def display_rel(path: Path, group_src: Path) -> str:
    try:
        return path.relative_to(group_src).as_posix()
    except ValueError:
        return str(path)


def preview_compression(groups: list[dict], options: dict) -> None:
    if not options["compress"]:
        print("[dry-run] options.compress=false，不会压缩或删除任何原图")
        return
    if not PILLOW_AVAILABLE:
        print("[dry-run] 未安装 Pillow，不会压缩或删除任何原图（可执行 pip install pillow）", file=sys.stderr)
        return

    cache_raw = load_json(CACHE_FILE)
    old_kept = load_kept_cache(cache_raw, options)
    target_label = TARGETS[options["format"]]["ext"]
    will_compress = will_keep = skipped = 0

    for group in groups:
        paths = collect_images(group["src"])
        if not paths:
            continue
        print(f"[dry-run] 分组 {group['name']}（{len(paths)} 张）")
        for path in paths:
            rel = display_rel(path, group["src"])
            stat = path.stat()
            kept_key = source_cache_key(path)
            cached = old_kept.get(kept_key)
            if cached and cached.get("mtime_ns") == stat.st_mtime_ns and cached.get("size") == stat.st_size:
                print(f"  [skip] {rel}: 之前已确认压缩后不会更小，保留原文件")
                skipped += 1
                continue

            plan = plan_compression(path, options)
            action = plan["action"]
            if action == "write":
                if plan["same_path"]:
                    print(
                        f"  [compress] {rel}: {plan['original_size']} -> {plan['new_size']} 字节，"
                        f"将覆盖原文件（删除未压缩原图）"
                    )
                else:
                    target_rel = display_rel(plan["target"], group["src"])
                    print(
                        f"  [compress] {rel}: {plan['original_size']} -> {plan['new_size']} 字节，"
                        f"将生成 {target_rel} 并删除原图"
                    )
                will_compress += 1
            elif action == "keep":
                print(
                    f"  [keep] {rel}: 压缩后 {plan['new_size']} >= 原图 {plan['original_size']} 字节，保留原文件"
                )
                will_keep += 1
            elif action == "conflict":
                print(
                    f"  [warn] {rel}: 目标 {display_rel(plan['target'], group['src'])} 已存在，保留原文件不删除"
                )
                skipped += 1
            else:
                reason = plan.get("reason")
                if reason == "already-ok":
                    print(f"  [skip] {rel}: 已是 {target_label} 且尺寸达标")
                elif reason == "unrecognized":
                    hint = "（HEIC 可安装 pillow-heif）" if path.suffix.lower() in {".heic", ".heif"} else ""
                    print(f"  [warn] {rel}: 无法识别图片格式，保留原文件不删除{hint}: {plan.get('error', '')}")
                elif reason == "unsupported-format":
                    print(f"  [warn] {rel}: 格式 {plan.get('format')} 不支持自动压缩，保留原文件不删除")
                elif reason == "animated":
                    print(f"  [skip] {rel}: 动图跳过压缩，保留原文件")
                elif reason == "invalid-output":
                    print(f"  [warn] {rel}: 压缩结果校验失败，保留原文件不删除: {plan.get('error', '')}")
                skipped += 1

    print(
        f"[dry-run] 计划压缩/删除 {will_compress} 张，保留原图 {will_keep} 张，跳过 {skipped} 张；"
        f"未修改任何文件"
    )


def sync(config_path: Path, output_dir: Path, rebuild: bool, clean: bool, dry_run: bool) -> None:
    options, groups = load_config(config_path)
    if dry_run:
        preview_compression(groups, options)
        return

    if clean and output_dir.exists():
        shutil.rmtree(output_dir)
    blobs_dir = output_dir / "blobs"
    manifests_dir = output_dir / "manifests"
    blobs_dir.mkdir(parents=True, exist_ok=True)
    manifests_dir.mkdir(parents=True, exist_ok=True)

    cache_raw = load_json(CACHE_FILE)
    old_files = {} if rebuild else (cache_raw.get("files") if isinstance(cache_raw.get("files"), dict) else {})
    if cache_raw.get("version") not in (None, 1, 2):
        old_files = {}
    old_kept = load_kept_cache(cache_raw, options)
    new_kept: dict[str, dict] = {}
    new_cache: dict[str, dict] = {}

    active_blobs: set[str] = set()
    active_manifests: set[str] = set()
    pillow_warned = False

    for group in groups:
        ghash = group["hash"]
        password = group["password"]
        src_dir = group["src"]
        source_paths = collect_images(src_dir)
        effective_paths: list[Path] = []

        if options["compress"]:
            if not PILLOW_AVAILABLE:
                if not pillow_warned:
                    print("[warn] 未安装 Pillow，跳过自动压缩与原图删除（可执行 pip install pillow）", file=sys.stderr)
                    pillow_warned = True
                effective_paths = source_paths
            else:
                for path in source_paths:
                    rel_old = display_rel(path, src_dir)
                    stat = path.stat()
                    kept_key = source_cache_key(path)
                    cached_kept = old_kept.get(kept_key)
                    if cached_kept and cached_kept.get("mtime_ns") == stat.st_mtime_ns and cached_kept.get("size") == stat.st_size:
                        new_kept[kept_key] = cached_kept
                        effective_paths.append(path)
                        continue

                    plan = plan_compression(path, options)
                    action = plan["action"]
                    if action == "write":
                        try:
                            new_path = apply_compression(plan)
                        except Exception as exc:
                            print(f"[warn] 压缩结果写入或校验失败，保留原文件: {rel_old}: {exc}", file=sys.stderr)
                            effective_paths.append(path)
                            continue
                        rel_new = display_rel(new_path, src_dir)
                        if plan["same_path"]:
                            print(
                                f"[compress] {rel_old}: {plan['original_size']} -> {plan['new_size']} 字节，"
                                f"已覆盖原文件（压缩 + 去 EXIF）"
                            )
                        else:
                            print(
                                f"[compress] {rel_old}: {plan['original_size']} -> {plan['new_size']} 字节，"
                                f"输出 {rel_new} 并已删除原图"
                            )
                        effective_paths.append(new_path)
                    elif action == "keep":
                        new_kept[kept_key] = {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size}
                        print(
                            f"[keep] {rel_old}: 压缩后 {plan['new_size']} >= 原图 {plan['original_size']} 字节，保留原文件"
                        )
                        effective_paths.append(path)
                    elif action == "conflict":
                        print(
                            f"[warn] {rel_old}: 目标 {display_rel(plan['target'], src_dir)} 已存在，跳过压缩并保留原文件",
                            file=sys.stderr,
                        )
                        effective_paths.append(path)
                    else:
                        reason = plan.get("reason")
                        if reason == "unrecognized":
                            hint = "（HEIC 可安装 pillow-heif）" if path.suffix.lower() in {".heic", ".heif"} else ""
                            print(
                                f"[warn] {rel_old}: 无法识别图片格式，保留原文件不删除{hint}: {plan.get('error', '')}",
                                file=sys.stderr,
                            )
                        elif reason == "unsupported-format":
                            print(
                                f"[warn] {rel_old}: 格式 {plan.get('format')} 不支持自动压缩，保留原文件不删除",
                                file=sys.stderr,
                            )
                        elif reason == "animated":
                            print(f"[warn] {rel_old}: 动图跳过压缩，保留原文件不删除", file=sys.stderr)
                        elif reason == "invalid-output":
                            print(
                                f"[warn] {rel_old}: 压缩结果校验失败，保留原文件不删除: {plan.get('error', '')}",
                                file=sys.stderr,
                            )
                        effective_paths.append(path)
        else:
            effective_paths = source_paths

        # 压缩后可能出现重命名/替换，统一去重后再加密
        seen: set[str] = set()
        active_paths: list[Path] = []
        for p in effective_paths:
            key = str(p.resolve())
            if key not in seen and p.exists():
                seen.add(key)
                active_paths.append(p)

        items = []
        encrypted = reused = 0

        for file_path in active_paths:
            rel = display_rel(file_path, src_dir)
            stat = file_path.stat()
            cache_key = f"{ghash}:{rel}"
            cached = old_files.get(cache_key)

            blob_name = None
            if (
                cached
                and cached.get("mtime_ns") == stat.st_mtime_ns
                and cached.get("size") == stat.st_size
                and cached.get("type")
            ):
                candidate = cached.get("blob")
                if candidate and (blobs_dir / candidate).is_file():
                    blob_name = candidate

            if blob_name:
                entry = cached
                reused += 1
            else:
                raw, mime, width, height = inspect_image(file_path)
                blob_name = f"{uuid.uuid4().hex}.enc"
                write_atomic(blobs_dir / blob_name, encrypt_bytes(raw, password))
                entry = {
                    "mtime_ns": stat.st_mtime_ns,
                    "size": stat.st_size,
                    "blob": blob_name,
                    "type": mime,
                }
                if width and height:
                    entry["width"] = width
                    entry["height"] = height
                encrypted += 1

            new_cache[cache_key] = entry
            active_blobs.add(blob_name)

            item = {"src": f"blobs/{blob_name}", "type": entry["type"]}
            if entry.get("width") and entry.get("height"):
                item["width"] = entry["width"]
                item["height"] = entry["height"]
            # 兼容 captions 仍使用原文件名（例如原 photo.png 压缩后变成 photo.webp）
            caption = resolve_caption(group["captions"], rel)
            if caption:
                item["title"] = caption
            items.append(item)

        manifest = {"version": 1, "items": items}
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        manifest_name = f"{ghash}.json.enc"
        write_atomic(manifests_dir / manifest_name, encrypt_bytes(manifest_bytes, password))
        active_manifests.add(manifest_name)

        print(
            f"[group] {group['name']}: {len(items)} 张（新加密 {encrypted}，复用 {reused}）"
            f" -> manifests/{manifest_name}"
        )

    # 自动同步清理：删除已从配置移除的分组/照片对应的旧密文
    removed = 0
    for directory, active in ((blobs_dir, active_blobs), (manifests_dir, active_manifests)):
        for path in directory.iterdir():
            if not path.is_file():
                continue
            if path.name.endswith(".tmp") or (path.suffix == ".enc" and path.name not in active):
                path.unlink()
                removed += 1

    cache_payload = {
        "version": 2,
        "files": new_cache,
        "compression": {
            "options": compression_signature(options),
            "kept": new_kept,
        },
    }
    write_atomic(CACHE_FILE, json.dumps(cache_payload, ensure_ascii=False, indent=2).encode("utf-8"))
    print(f"完成：密文输出目录 {output_dir}，清理旧文件 {removed} 个")


def main() -> None:
    parser = argparse.ArgumentParser(description="压缩/去 EXIF 隐私照片并加密到 assets/private/")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="配置文件路径（默认 private_config.json）")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="密文输出目录（默认 assets/private）")
    parser.add_argument("--rebuild", action="store_true", help="忽略本地缓存，全部重新加密")
    parser.add_argument("--clean", action="store_true", help="先清空输出目录再完整生成")
    parser.add_argument("--dry-run", action="store_true", help="仅预览将要压缩/删除的原图，不修改任何文件")
    args = parser.parse_args()

    config_path = args.config if args.config.is_absolute() else (ROOT / args.config)
    output_dir = args.output if args.output.is_absolute() else (ROOT / args.output)
    sync(config_path.resolve(), output_dir.resolve(), args.rebuild, args.clean, args.dry_run)


if __name__ == "__main__":
    main()
