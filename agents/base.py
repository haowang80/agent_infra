"""
BaseAgent — 所有 agent 的基类
职责: 定义接口契约，不含任何业务逻辑。

子类只需实现 _run()，infra 层 (harness/runtime/billing/tracing/memory)
完全透明，无需感知。

新增支持:
  - Tool : 子类声明 tools=[...]，通过 set_tool_executor() 注入，调用 self.execute_tool()
  - Memory: 通过 set_memory_store() 注入，调用 self.remember() / self.recall()
"""
from abc import ABC, abstractmethod
from typing import Any, Optional

from core.memory import MemoryItem, MemoryScope, MemoryStore
from core.runtime import AgentContext, AgentResult
from core.tools import ToolExecutor, ToolResult


class BaseAgent(ABC):
    def __init__(
        self,
        name: str,
        capabilities: list[str],
        description: str = "",
        tools: Optional[list[str]] = None,
    ):
        self.name         = name
        self.capabilities = capabilities
        self.description  = description
        self.tools        = tools or []  # 本 Agent 声明需要的工具名列表
        self._tool_executor: Optional[ToolExecutor] = None
        self._memory_store: Optional[MemoryStore] = None

    def set_tool_executor(self, executor: ToolExecutor) -> None:
        """
        由外部 infra 注入 ToolExecutor。
        会在注入时检查 Agent 声明的工具是否都已注册。
        """
        self._tool_executor = executor
        for tool_name in self.tools:
            if executor.registry.get(tool_name) is None:
                raise ValueError(
                    f"Agent '{self.name}' requires tool '{tool_name}' but it is not registered"
                )

    async def execute_tool(self, name: str, args: dict) -> ToolResult:
        """
        子类调用工具的统一入口。
        如果未注入 ToolExecutor，直接返回失败结果。
        """
        if self._tool_executor is None:
            return ToolResult(
                content=f"Tool executor not configured for agent '{self.name}'",
                success=False,
            )
        return await self._tool_executor.execute(name, args)

    def set_memory_store(self, store: MemoryStore) -> None:
        """由外部 infra 注入 MemoryStore"""
        self._memory_store = store

    async def remember(
        self,
        key: str,
        value: Any,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> None:
        """
        保存记忆。
        未配置 MemoryStore 时静默跳过，不中断业务逻辑。
        """
        if self._memory_store is not None:
            await self._memory_store.save(key, value, scope=scope, scope_id=scope_id)

    async def recall(
        self,
        query: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
        top_k: int = 5,
    ) -> list[MemoryItem]:
        """检索记忆。未配置时返回空列表。"""
        if self._memory_store is None:
            return []
        return await self._memory_store.recall(query, scope=scope, scope_id=scope_id, top_k=top_k)

    @abstractmethod
    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        """
        子类实现业务逻辑。
        规范:
          - token_usage 只报告本 agent 自己的消耗，不包含子调用
          - context 原样传入，子调用需 context.child()
          - 使用工具时通过 self.execute_tool(name, args)
        """
        ...

    def __repr__(self) -> str:
        return f"Agent({self.name}, caps={self.capabilities}, tools={self.tools})"
