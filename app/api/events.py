"""SSE 端点：GET /api/events?job_id=&since=

事件以 id 为游标；前端持 cursor 断线重连续传。慢消费者在队列满时丢事件，
由前端检测 id 跳变后重新快照对齐。
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ..core.events import EventStore

router = APIRouter()


def create_events_router(get_store) -> APIRouter:
    r = APIRouter()

    @r.get("/api/events/replay")
    async def replay_events(job_id: str = Query(...), since: int = Query(0, ge=0)):
        """历史事件 JSON 数组：前端打开任务页时全量回放重建日志/状态。"""
        store = get_store()
        evs = await store.replay(since=since, job_id=job_id, limit=50000)
        return [{"id": e.id, "ts": e.ts, "job_id": e.job_id, "case_id": e.case_id,
                 "stage": e.stage, "type": e.type, "payload": e.payload} for e in evs]

    @r.get("/api/events")
    async def events(request: Request, job_id: str | None = Query(None),
                     since: int = Query(0, ge=0)):
        store = get_store()
        async def gen():
            agen = store.stream(job_id=job_id, since=since)
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev = await agen.__anext__()
                    except StopAsyncIteration:
                        break
                    if ev is None:
                        yield ": hb\n\n"
                        continue
                    yield f"id: {ev.id}\ndata: {ev.to_sse()}\n\n"
            finally:
                await agen.aclose()

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})

    return r
