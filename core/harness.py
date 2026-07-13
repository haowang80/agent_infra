"""
Harness Engineering — Agent 执行框架
核心概念:
  - Hook system    : pre_execute / post_execute / on_error 三个生命周期钩子
  - Middleware     : 横切关注点 (tracing, billing, 安全) 与 agent 业务逻辑完全解耦
  - Circuit Breaker: 防止级联失败 (CLOSED → OPEN → HALF_OPEN)

关键设计思路:
  agent 代码只关心业务逻辑。
  tracing、billing、rate-limit、注入检测 全部通过 hook 注入，
  不改任何 agent 代码即可添加 / 移除横切能力。
"""
import asyncio
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from core.runtime import AgentContext, AgentResult, AgentRuntime


# ─── Hook System ─────────────────────────────────────────────────────────────

@dataclass
class HookSet:
    pre_execute:  list[Callable] = field(default_factory=list)
    post_execute: list[Callable] = field(default_factory=list)
    on_error:     list[Callable] = field(default_factory=list)


# ─── Circuit Breaker ─────────────────────────────────────────────────────────

class CBState(Enum):
    CLOSED    = "closed"     # 正常，放行
    OPEN      = "open"       # 熔断，快速失败
    HALF_OPEN = "half_open"  # 试探恢复


class CircuitBreaker:
    """
    熔断器 — 防止下游 agent 故障扩散。
    threshold: 连续失败次数触发熔断
    recovery_s: OPEN 后等待多少秒进入 HALF_OPEN 试探
    """

    def __init__(self, threshold: int = 3, recovery_s: float = 5.0):
        self.threshold  = threshold
        self.recovery_s = recovery_s
        self._state     = CBState.CLOSED
        self._failures  = 0
        self._opened_at = 0.0

    @property
    def state(self) -> CBState:
        if self._state == CBState.OPEN:
            if time.time() - self._opened_at > self.recovery_s:
                self._state = CBState.HALF_OPEN
        return self._state

    def record_success(self) -> None:
        self._failures = 0
        self._state    = CBState.CLOSED

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.threshold:
            self._state    = CBState.OPEN
            self._opened_at = time.time()
            print(f"  [circuit-breaker] ⚡ OPEN after {self._failures} failures")

    def allow(self) -> bool:
        s = self.state
        if s == CBState.CLOSED:
            return True
        if s == CBState.HALF_OPEN:
            return True  # 放一个试探请求
        return False      # OPEN: 快速失败


# ─── Harness ─────────────────────────────────────────────────────────────────

class Harness:
    """
    Agent 执行框架。
    执行流程: pre_hooks → [circuit check] → runtime.execute → post_hooks
                                                  ↓ error
                                             on_error_hooks
    """

    def __init__(self, runtime: AgentRuntime):
        self.runtime  = runtime
        self.hooks    = HookSet()
        self._breakers: dict[str, CircuitBreaker] = {}

    def add_hook(self, stage: str, fn: Callable) -> None:
        """
        stage: "pre_execute" | "post_execute" | "on_error"
        fn 签名:
          pre_execute(agent, message, context) → None
          post_execute(agent, result)          → None
          on_error(agent, error, context)      → None
        所有 hook 均为 async。
        """
        getattr(self.hooks, stage).append(fn)
        print(f"  [harness]  ✓ hook registered: {fn.__name__} → {stage}")

    def _breaker(self, agent_name: str) -> CircuitBreaker:
        if agent_name not in self._breakers:
            self._breakers[agent_name] = CircuitBreaker()
        return self._breakers[agent_name]

    async def run(self, agent, message: str, context: AgentContext) -> AgentResult:
        breaker = self._breaker(agent.name)

        if not breaker.allow():
            raise RuntimeError(f"[circuit-breaker] {agent.name} is OPEN, fast-fail")

        # pre-execute hooks
        for hook in self.hooks.pre_execute:
            await hook(agent, message, context)

        try:
            result = await self.runtime.execute(agent, message, context)
            breaker.record_success()
        except Exception as e:
            breaker.record_failure()
            for hook in self.hooks.on_error:
                await hook(agent, e, context)
            raise

        # post-execute hooks
        for hook in self.hooks.post_execute:
            await hook(agent, result)

        return result
