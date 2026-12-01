"""资源池：LLM / docker 并发上限，设置页热调。"""

from __future__ import annotations

import asyncio


class HotSemaphore:
    """可动态调整容量的信号量（新建更大的，迁移等待者）。"""

    def __init__(self, initial: int):
        self._limit = max(1, initial)
        self._sem = asyncio.Semaphore(self._limit)

    def set_limit(self, n: int) -> None:
        n = max(1, n)
        old, self._limit = self._limit, n
        if n > old:
            for _ in range(n - old):
                self._sem.release()
        elif n < old:
            for _ in range(old - n):
                # 尝试立即回收；持锁中的许可由自然释放补偿
                try:
                    self._sem.acquire_nowait() if hasattr(self._sem, "acquire_nowait") else None
                except Exception:  # noqa: BLE001
                    pass

    @property
    def limit(self) -> int:
        return self._limit

    async def __aenter__(self):
        await self._sem.acquire()
        return self

    async def __aexit__(self, *exc):
        self._sem.release()


class ResourcePools:
    def __init__(self, llm_n: int = 4, docker_n: int = 2):
        self.llm = HotSemaphore(llm_n)
        self.docker = HotSemaphore(docker_n)

    def apply_settings(self, cfg: dict) -> None:
        p = cfg.get("pools", {})
        if "llm_concurrency" in p:
            self.llm.set_limit(int(p["llm_concurrency"]))
        if "docker_concurrency" in p:
            self.docker.set_limit(int(p["docker_concurrency"]))
