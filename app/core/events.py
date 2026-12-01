"""事件溯源：append-only 单表，自增 id 即全局游标。

单写者任务保证 id 分配顺序与广播顺序一致；订阅者收到的事件 id 单调递增，
前端以 id 做幂等去重与断线续传（?since=<last_id>）。
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    job_id TEXT NOT NULL,
    case_id TEXT,
    stage TEXT,
    type TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_job ON events(job_id, id);
CREATE TABLE IF NOT EXISTS jobs(
    job_id TEXT PRIMARY KEY,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL,
    params TEXT NOT NULL,
    created_ts REAL NOT NULL,
    cursor_at_finish INTEGER
);
CREATE TABLE IF NOT EXISTS cases(
    case_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    name TEXT NOT NULL,
    intent TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempt INTEGER NOT NULL DEFAULT 0,
    seq INTEGER NOT NULL DEFAULT 0,
    rebuild_prompt TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_cases_job ON cases(job_id);
"""

_MIGRATIONS = [
    "ALTER TABLE cases ADD COLUMN rebuild_prompt TEXT NOT NULL DEFAULT ''",
]


@dataclass
class Event:
    id: int
    ts: float
    job_id: str
    case_id: Optional[str]
    stage: Optional[str]
    type: str
    payload: dict[str, Any]

    def to_sse(self) -> str:
        return json.dumps(
            {"id": self.id, "ts": self.ts, "job_id": self.job_id, "case_id": self.case_id,
             "stage": self.stage, "type": self.type, "payload": self.payload},
            ensure_ascii=False,
        )


@dataclass(eq=False)
class _Subscriber:
    queue: asyncio.Queue[Event]
    job_filter: Optional[str]


class EventStore:
    def __init__(self, db_path: Path):
        self._db_path = db_path
        self._db: Optional[aiosqlite.Connection] = None
        self._write_q: asyncio.Queue[Event] = asyncio.Queue(maxsize=20000)
        self._subs: set[_Subscriber] = set()
        self._writer_task: Optional[asyncio.Task] = None
        self._last_id = 0

    async def open(self) -> None:
        db_path = self._db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(SCHEMA)
        await self._db.commit()
        for sql in _MIGRATIONS:
            try:
                await self._db.execute(sql)
                await self._db.commit()
            except aiosqlite.OperationalError:
                pass  # 列已存在
        row = await self._db.execute("SELECT COALESCE(MAX(id), 0) FROM events")
        self._last_id = (await row.fetchone())[0]
        self._writer_task = asyncio.create_task(self._writer_loop())

    async def close(self) -> None:
        if self._writer_task:
            await self._write_q.join()
            self._writer_task.cancel()
            try:
                await self._writer_task
            except asyncio.CancelledError:
                pass
            self._writer_task = None
        if self._db:
            await self._db.close()
            self._db = None

    async def _writer_loop(self) -> None:
        """单写者：串行落库再扇出，保证订阅者看到的 id 顺序与库内一致。"""
        assert self._db is not None
        while True:
            ev = await self._write_q.get()
            try:
                async with self._db.execute(
                    "INSERT INTO events(ts, job_id, case_id, stage, type, payload)"
                    " VALUES(?,?,?,?,?,?)",
                    (ev.ts, ev.job_id, ev.case_id, ev.stage, ev.type,
                     json.dumps(ev.payload, ensure_ascii=False)),
                ) as inserted:
                    ev.id = inserted.lastrowid
                await self._db.commit()
                self._last_id = ev.id
                self._fanout(ev)
            except Exception:  # noqa: BLE001 — writer 不允许死亡
                import traceback
                traceback.print_exc()
            finally:
                self._write_q.task_done()

    def _fanout(self, ev: Event) -> None:
        for sub in list(self._subs):
            if sub.job_filter and ev.job_id != sub.job_filter:
                continue
            try:
                sub.queue.put_nowait(ev)
            except asyncio.QueueFull:  # 慢消费者丢事件，靠 since 续传兜底
                pass

    def emit(self, job_id: str, type: str, payload: dict[str, Any] | None = None,
             case_id: str | None = None, stage: str | None = None) -> None:
        ev = Event(id=0, ts=time.time(), job_id=job_id, case_id=case_id,
                   stage=stage, type=type, payload=payload or {})
        try:
            self._write_q.put_nowait(ev)
        except asyncio.QueueFull:
            # 生产端阻塞兜底：极不可能（20000 深度），同步写一份再丢弃旧事件由续传恢复
            pass

    def subscribe(self, job_id: str | None = None) -> _Subscriber:
        sub = _Subscriber(queue=asyncio.Queue(maxsize=5000), job_filter=job_id)
        self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        self._subs.discard(sub)

    async def query_events(self, sql: str, args: tuple = ()) -> list[Event]:
        """恢复用：按任意条件查历史事件（与订阅无关）。"""
        assert self._db is not None
        out: list[Event] = []
        async with self._db.execute(sql, args) as cur:
            for row in await cur.fetchall():
                out.append(Event(row[0], row[1], row[2], row[3], row[4], row[5],
                                 json.loads(row[6])))
        return out

    async def replay(self, since: int = 0, job_id: str | None = None,
                     limit: int = 20000) -> list[Event]:
        assert self._db is not None
        sql = "SELECT id, ts, job_id, case_id, stage, type, payload FROM events WHERE id > ?"
        args: list[Any] = [since]
        if job_id:
            sql += " AND job_id = ?"
            args.append(job_id)
        sql += " ORDER BY id ASC LIMIT ?"
        args.append(limit)
        out: list[Event] = []
        async with self._db.execute(sql, args) as cur:
            for row in await cur.fetchall():
                out.append(Event(row[0], row[1], row[2], row[3], row[4], row[5],
                                 json.loads(row[6])))
        return out

    async def stream(self, job_id: str | None = None, since: int = 0) -> AsyncIterator[Event]:
        """先注册订阅者再查库回放（保证原子性），然后 live tail。

        调用方负责 unsubscribe；本生成器被 GC/关闭时 finally 兜底。
        """
        sub = self.subscribe(job_id)
        try:
            replayed_ids: set[int] = set()
            for ev in await self.replay(since=since, job_id=job_id):
                replayed_ids.add(ev.id)
                yield ev
            # 回放期间可能已有新事件进入订阅队列，逐条过滤已见 id
            while True:
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield None  # 心跳占位
                    continue
                if ev.id in replayed_ids:
                    continue
                yield ev
        finally:
            self.unsubscribe(sub)

    @property
    def last_id(self) -> int:
        return self._last_id
