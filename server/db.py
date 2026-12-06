from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import aiosqlite
import sqlite_vec


class DatabaseManager:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self._conn: aiosqlite.Connection | None = None
        self._identity: tuple[int, int] | None = None
        self._lock = asyncio.Lock()

    def _current_identity(self) -> tuple[int, int]:
        stat = self.db_path.stat()
        return stat.st_ino, stat.st_mtime_ns

    async def _open(self, identity: tuple[int, int]) -> aiosqlite.Connection:
        conn = await aiosqlite.connect(
            f"file:{self.db_path.as_posix()}?mode=ro",
            uri=True,
        )
        conn.row_factory = aiosqlite.Row
        try:
            await conn.enable_load_extension(True)
            await conn.load_extension(sqlite_vec.loadable_path())
            await conn.enable_load_extension(False)
            await conn.execute("PRAGMA query_only = ON")
        except Exception:
            await conn.close()
            raise
        self._conn = conn
        self._identity = identity
        return conn

    async def connection(self) -> aiosqlite.Connection:
        identity = self._current_identity()
        async with self._lock:
            if self._conn is None or self._identity != identity:
                if self._conn is not None:
                    await self._conn.close()
                    self._conn = None
                return await self._open(identity)
            return self._conn

    @property
    def identity(self) -> tuple[int, int] | None:
        return self._identity

    def identity_payload(self) -> dict[str, object]:
        if self._identity is None:
            return {"inode": None, "mtime": None, "mtime_ns": None}
        inode, mtime_ns = self._identity
        return {
            "inode": inode,
            "mtime": datetime.fromtimestamp(mtime_ns / 1_000_000_000).isoformat(timespec="seconds"),
            "mtime_ns": mtime_ns,
        }

    async def close(self) -> None:
        async with self._lock:
            if self._conn is not None:
                await self._conn.close()
                self._conn = None
            self._identity = None
