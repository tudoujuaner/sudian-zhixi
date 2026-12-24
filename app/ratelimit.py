"""进程内的失败尝试限流（按客户端地址）。

为什么需要：填写码是 6–8 位数字，单条记录上的失败计数只有在“猜中了某间宿舍”
时才可能累加，而猜错时根本不知道该记到哪间宿舍。因此必须在入口做按来源的限流。

实现为单进程内存滑动窗口：简单、无额外依赖；进程重启后清零，
多实例部署时应替换为共享存储（见 docs/DEPLOY.md）。
"""

from __future__ import annotations

import threading
import time


class AttemptLimiter:
    def __init__(self, max_failures: int, window_seconds: int, lock_seconds: int):
        self.max_failures = max_failures
        self.window = window_seconds
        self.lock_seconds = lock_seconds
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _prune(self, state: dict, now: float) -> None:
        state["failures"] = [t for t in state["failures"] if now - t <= self.window]

    def status(self, key: str) -> tuple[bool, int]:
        """返回 (是否锁定, 剩余秒数)。"""
        now = time.time()
        with self._lock:
            state = self._data.get(key)
            if not state:
                return False, 0
            locked_until = state.get("locked_until", 0)
            if locked_until > now:
                return True, int(locked_until - now)
            if locked_until:
                state["locked_until"] = 0
            self._prune(state, now)
            return False, 0

    def record_failure(self, key: str) -> None:
        now = time.time()
        with self._lock:
            state = self._data.setdefault(key, {"failures": [], "locked_until": 0})
            self._prune(state, now)
            state["failures"].append(now)
            if len(state["failures"]) >= self.max_failures:
                state["locked_until"] = now + self.lock_seconds
                state["failures"] = []

    def reset(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
