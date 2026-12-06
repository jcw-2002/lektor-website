from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    db_path: Path
    api_base: str
    api_key: str
    model: str
    dim: int
    timeout: float

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=Path(os.getenv("KNOWLEDGE_DB", str(REPO_ROOT / "knowledge.db"))).resolve(),
            api_base=os.getenv("EMBEDDING_API_BASE", "").strip().strip('"').strip("'"),
            api_key=os.getenv("EMBEDDING_API_KEY", "").strip().strip('"').strip("'"),
            model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3").strip(),
            dim=int(os.getenv("EMBEDDING_DIM", "1024")),
            timeout=float(os.getenv("EMBEDDING_TIMEOUT", "10")),
        )
