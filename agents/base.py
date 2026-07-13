"""
BaseAgent — 所有 agent 的基类
职责: 定义接口契约，不含任何业务逻辑。

子类只需实现 _run()，infra 层 (harness/runtime/billing/tracing)
完全透明，无需感知。

新增 Tool 支持:
  - 子类在 __init__ 中声明 tools=["tool_name", ...]
  - 通过 set_tool_executor() 注入 ToolExecutor
  - 子类在 _run() 中调用 self.execute_tool(name, args) 使用工具
"""
from abc import ABC, abstractmethod
from typing import Optional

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
