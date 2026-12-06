from __future__ import annotations

import asyncio

import httpx

from .settings import Settings

MAX_RETRIES = 3


def _clean(value: str) -> str:
    value = value.strip().strip('"').strip("'")
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value


async def embed_query(text: str, settings: Settings) -> list[float]:
    api_base = _clean(settings.api_base)
    api_key = _clean(settings.api_key)
    if not api_base or not api_key:
        raise RuntimeError("未配置 EMBEDDING_API_BASE 或 EMBEDDING_API_KEY")

    url = f"{api_base.rstrip('/')}/embeddings"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {"model": settings.model, "input": [text]}

    async with httpx.AsyncClient(timeout=settings.timeout, headers=headers) as client:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()["data"]
                vector = sorted(data, key=lambda item: item.get("index", 0))[0]["embedding"]
                if len(vector) != settings.dim:
                    raise RuntimeError(
                        f"Embedding 维度不匹配：期望 {settings.dim}，实际 {len(vector)}"
                    )
                return [float(value) for value in vector]
            except (httpx.HTTPStatusError, httpx.RequestError, KeyError, IndexError, ValueError) as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                retryable = status in {408, 429} or (status is not None and status >= 500) or status is None
                if not retryable or attempt >= MAX_RETRIES:
                    raise RuntimeError(f"Embedding 调用失败：{exc}") from exc
                await asyncio.sleep(min(2 ** (attempt - 1), 8))
    raise RuntimeError("Embedding 调用失败")
