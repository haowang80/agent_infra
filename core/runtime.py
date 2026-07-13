"""
Agent Runtime — 执行引擎
核心概念:
  - AgentContext   : 跨 agent 传播 trace/session 信息 (不可变，child() 创建子上下文)
  - AgentResult    : agent 执行结果 + token 用量
  - AgentRuntime   : 生命周期管理 + async 执行 + 重试 + 并发
"""
import asyncio
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class AgentStatus(Enum):
    IDLE    = "idle"
    RUNNING = "running"
    DONE    = "done"
    ERROR   = "error"


@dataclass
class AgentContext:
    """
    执行上下文 — 贯穿整个 agent 调用链。
    每一层 agent 调用 child() 生成子 span，trace_id / session_id 保持不变。
    """
    trace_id:       str           = field(default_factory=lambda: uuid.uuid4().hex[:8])
    span_id:        str           = field(default_factory=lambda: uuid.uuid4().hex[:8])
    parent_span_id: Optional[str] = None
    session_id:     str           = field(default_factory=lambda: uuid.uuid4().hex[:8])
    depth:          int           = 0  # 调用深度，防止无限递归

    def child(self) -> "AgentContext":
        """创建子 span — trace_id/session_id 不变，parent_span_id 指向当前 span"""
        return AgentContext(
            trace_id=self.trace_id,
            span_id=uuid.uuid4().hex[:8],
            parent_span_id=self.span_id,
            session_id=self.session_id,
            depth=self.depth + 1,
        )


@dataclass
class AgentResult:
    content:     str
    agent_name:  str
    context:     AgentContext
    status:      AgentStatus = AgentStatus.DONE
    token_usage: dict        = field(default_factory=lambda: {"input": 0, "output": 0})


class AgentRuntime:
    """
    Agent 执行引擎。
    设计要点:
      - execute()          : 单 agent 异步执行，带 timeout + exponential backoff 重试
      - execute_parallel() : gather 多个 agent 并行执行 (multi-agent 协作的基础)
      - stats              : 实时查看各 agent 运行状态
    """

    def __init__(self, max_retries: int = 2, timeout: float = 10.0):
        self.max_retries = max_retries
        self.timeout     = timeout
        self._pool: dict[str, AgentStatus] = {}

    async def execute(self, agent, message: str, context: AgentContext) -> AgentResult:
        if context.depth > 10:
            raise RecursionError(f"Agent call depth exceeded: {context.depth}")

        key = f"{agent.name}:{context.span_id}"
        self._pool[key] = AgentStatus.RUNNING

        last_err: Exception = RuntimeError("unknown")
        for attempt in range(self.max_retries + 1):
            try:
                result = await asyncio.wait_for(
                    agent._run(message, context),
                    timeout=self.timeout,
                )
                self._pool[key] = AgentStatus.DONE
                return result
            except Exception as e:
                last_err = e
                if attempt < self.max_retries:
                    await asyncio.sleep(0.05 * 2 ** attempt)  # exponential backoff

        self._pool[key] = AgentStatus.ERROR
        raise last_err

    async def execute_parallel(self, tasks: list[tuple]) -> list:
        """
        并行执行多个 agent。
        tasks = [(agent, message, context), ...]
        返回 list[AgentResult | Exception]，异常不会中断其他任务。
        """
        coros = [self.execute(a, m, c) for a, m, c in tasks]
        return await asyncio.gather(*coros, return_exceptions=True)

    @property
    def stats(self) -> dict:
        from collections import Counter
        return dict(Counter(self._pool.values()))
