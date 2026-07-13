"""
Tool System — Agent 外部能力扩展框架

核心概念:
  - Tool           : 一个可被 Agent 调用的外部能力（查订单、算退款、查知识库等）
  - ToolRegistry   : 注册中心，按名字管理所有可用工具
  - ToolExecutor   : 执行器，负责参数校验、超时控制、错误隔离
  - ToolResult     : 统一工具返回格式

设计思路:
  Agent 代码只声明"我需要哪些工具"，具体工具实现由外部注册。
  这样工具可以像插件一样新增、替换、复用，Agent 本身不需要关心实现细节。
"""
import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class ToolResult:
    """
    工具执行结果。

    content : 给 Agent 阅读的自然语言结果
    success : 是否执行成功
    data    : 结构化数据，方便 Agent 做后续判断或填充模板
    """
    content: str
    success: bool = True
    data:    dict = field(default_factory=dict)


@dataclass
class Tool:
    """
    工具定义。

    name        : 调用时使用的唯一标识
    description : 功能说明，未来可提供给 LLM 做工具选择
    fn          : 实际执行函数（async 或 sync）
    schema      : 参数 JSON-schema 描述（简化版，仅支持 object + properties）
    required    : 必填参数列表
    tags        : 能力标签，用于 capability-based 发现
    """
    name:        str
    description: str
    fn:          Callable
    schema:      dict = field(default_factory=dict)
    required:    list[str] = field(default_factory=list)
    tags:        list[str] = field(default_factory=list)


class ToolRegistry:
    """
    工具注册中心。

    核心接口:
      register(tool)        — 注册一个工具
      get(name)             — 按名字取工具
      list_all()            — 列出所有工具
      discover(tag)         — 按标签发现工具
    """

    def __init__(self):
        self._store: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._store:
            raise ValueError(f"Tool '{tool.name}' already registered")
        self._store[tool.name] = tool
        tags = ", ".join(tool.tags) or "-"
        print(f"  [tools]    ✓ registered: {tool.name:<20} tags=[{tags}]")

    def get(self, name: str) -> Optional[Tool]:
        return self._store.get(name)

    def list_all(self) -> list[Tool]:
        return list(self._store.values())

    def discover(self, tag: str) -> list[Tool]:
        """按标签发现工具，返回所有匹配的工具"""
        return [t for t in self._store.values() if tag in t.tags]


class ToolExecutionError(Exception):
    """工具执行异常"""
    pass


class ToolExecutor:
    """
    工具执行器。

    职责:
      1. 根据名字从 ToolRegistry 找到工具
      2. 校验入参是否符合 schema / required
      3. 调用工具函数（async 自动 await，sync 用线程池模拟非阻塞）
      4. 超时控制和错误包装，保证单个工具失败不会拖垮 Agent
    """

    def __init__(self, registry: ToolRegistry, default_timeout: float = 5.0):
        self.registry        = registry
        self.default_timeout = default_timeout

    def _validate(self, tool: Tool, args: dict[str, Any]) -> None:
        """简化版参数校验：检查必填字段"""
        for key in tool.required:
            if key not in args:
                raise ToolExecutionError(
                    f"Tool '{tool.name}' missing required argument: '{key}'"
                )

        # 如果有 schema.properties，额外检查类型（简化）
        props = tool.schema.get("properties", {})
        for key, value in args.items():
            expected = props.get(key, {}).get("type")
            if expected and not self._type_match(value, expected):
                raise ToolExecutionError(
                    f"Tool '{tool.name}' argument '{key}' expects {expected}, "
                    f"got {type(value).__name__}"
                )

    @staticmethod
    def _type_match(value: Any, expected: str) -> bool:
        type_map = {
            "string": str,
            "integer": int,
            "number":  (int, float),
            "boolean": bool,
            "array":   list,
            "object":  dict,
        }
        py_type = type_map.get(expected)
        if py_type is None:
            return True
        return isinstance(value, py_type)

    async def execute(self, name: str, args: dict[str, Any]) -> ToolResult:
        """
        执行指定工具。

        name : 工具名
        args : 参数字典
        """
        tool = self.registry.get(name)
        if tool is None:
            return ToolResult(
                content=f"Tool '{name}' not found",
                success=False,
                data={"error": "tool_not_found"},
            )

        try:
            self._validate(tool, args)
        except ToolExecutionError as e:
            return ToolResult(content=str(e), success=False, data={"error": "validation"})

        try:
            if asyncio.iscoroutinefunction(tool.fn):
                coro = tool.fn(**args)
            else:
                # sync 函数：放到默认 executor 避免阻塞事件循环
                loop = asyncio.get_running_loop()
                coro = loop.run_in_executor(None, lambda: tool.fn(**args))

            result = await asyncio.wait_for(coro, timeout=self.default_timeout)

            # 统一包装成 ToolResult
            if isinstance(result, ToolResult):
                return result
            if isinstance(result, dict):
                return ToolResult(
                    content=result.get("content", str(result)),
                    success=result.get("success", True),
                    data=result,
                )
            return ToolResult(content=str(result), success=True)

        except asyncio.TimeoutError:
            return ToolResult(
                content=f"Tool '{name}' execution timed out after {self.default_timeout}s",
                success=False,
                data={"error": "timeout"},
            )
        except Exception as e:
            return ToolResult(
                content=f"Tool '{name}' execution failed: {e}",
                success=False,
                data={"error": str(e)},
            )
