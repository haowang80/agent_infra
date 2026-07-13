"""
MCP (Model Context Protocol) Integration — 外部工具协议适配层

核心概念:
  - MCP 是 Anthropic 提出的开放协议，用 JSON-RPC 让 LLM 应用安全地连接外部服务。
  - MCP Server 可提供 Tools、Resources、Prompts、Sampling 四种能力。
  - 本模块只实现最常用的 "Tools" 能力，作为我们 Tool System 的扩展。

设计思路:
  不改动现有 ToolRegistry / ToolExecutor / Agent 代码，
  通过 MCPAdapter 把远程 MCP Server 上的工具"镜像"成本地 Tool 对象。
  Agent 调用时无感知，适配层负责 JSON-RPC 通信。

当前实现:
  - StdioMCPTransport : 通过子进程 stdio 与 MCP Server 通信
  - MCPClient         : 处理 initialize / tools/list / tools/call
  - MCPAdapter        : 将 MCP tool 定义转换为我们自己的 Tool 并注册

生产对应:
  可用官方 mcp SDK 替换，或扩展 SSE/WebSocket 传输。
"""
import asyncio
import json
import subprocess
from dataclasses import dataclass
from typing import Any, Optional

from core.tools import Tool, ToolRegistry, ToolResult


class MCPError(Exception):
    """MCP 协议错误"""
    pass


@dataclass
class MCPToolDefinition:
    """MCP Server 返回的 tool 定义"""
    name:        str
    description: str
    input_schema: dict  # JSON Schema


class StdioMCPTransport:
    """
    stdio 传输层。

    启动一个 MCP Server 子进程，通过其 stdin 写入 JSON-RPC 请求，
    从 stdout 读取响应。每行一个 JSON 对象。
    """

    def __init__(self, command: list[str]):
        self.command = command
        self.process: Optional[asyncio.subprocess.Process] = None
        self._lock   = asyncio.Lock()
        self._reader: Optional[asyncio.StreamReader] = None

    async def start(self) -> None:
        """启动 MCP Server 子进程"""
        self.process = await asyncio.create_subprocess_exec(
            *self.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._reader = self.process.stdout
        print(f"  [mcp]      ✓ started server: {' '.join(self.command)}")

    async def stop(self) -> None:
        """关闭子进程"""
        if self.process and self.process.returncode is None:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self.process.kill()
                await self.process.wait()
        print("  [mcp]      ✓ server stopped")

    async def send(self, message: dict) -> None:
        """向 stdin 发送一条 JSON-RPC 消息"""
        if not self.process or not self.process.stdin:
            raise MCPError("MCP transport not started")
        data = json.dumps(message, ensure_ascii=False)
        async with self._lock:
            self.process.stdin.write((data + "\n").encode())
            await self.process.stdin.drain()

    async def receive(self) -> dict:
        """从 stdout 读取一条 JSON-RPC 消息"""
        if not self._reader:
            raise MCPError("MCP transport not started")
        line = await self._reader.readline()
        if not line:
            raise MCPError("MCP server closed stdout unexpectedly")
        return json.loads(line.decode())


class MCPClient:
    """
    MCP 协议客户端。

    负责：
      1. initialize 握手
      2. tools/list 发现工具
      3. tools/call 调用工具
    """

    def __init__(self, transport: StdioMCPTransport):
        self.transport   = transport
        self._request_id = 0
        self._initialized = False

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    async def initialize(self) -> dict:
        """完成 MCP initialize 握手"""
        await self.transport.start()

        init_req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "agent_infra", "version": "1.0.0"},
            },
        }
        await self.transport.send(init_req)
        response = await self.transport.receive()

        if "error" in response:
            raise MCPError(f"initialize failed: {response['error']}")

        # 发送 initialized 通知（无 id）
        await self.transport.send({
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
        })

        self._initialized = True
        print(f"  [mcp]      ✓ initialized with server: {response['result']['serverInfo']}")
        return response["result"]

    async def list_tools(self) -> list[MCPToolDefinition]:
        """向 MCP Server 请求工具列表"""
        if not self._initialized:
            raise MCPError("MCP client not initialized")

        req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/list",
        }
        await self.transport.send(req)
        response = await self.transport.receive()

        if "error" in response:
            raise MCPError(f"tools/list failed: {response['error']}")

        tools = []
        for t in response["result"].get("tools", []):
            tools.append(MCPToolDefinition(
                name=t["name"],
                description=t.get("description", ""),
                input_schema=t.get("inputSchema", {}),
            ))
        print(f"  [mcp]      ✓ discovered {len(tools)} tool(s)")
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict:
        """调用 MCP Server 上的指定工具"""
        if not self._initialized:
            raise MCPError("MCP client not initialized")

        req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        await self.transport.send(req)
        response = await self.transport.receive()

        if "error" in response:
            raise MCPError(f"tools/call failed: {response['error']}")

        return response["result"]


class MCPAdapter:
    """
    MCP → Tool System 适配器。

    把 MCP Server 上的工具包装成本地 Tool 对象，注册到 ToolRegistry。
    这样现有 Agent 通过 ToolExecutor 即可无感知调用远程 MCP 工具。
    """

    def __init__(self, client: MCPClient, registry: ToolRegistry):
        self.client   = client
        self.registry = registry

    async def register_mcp_tools(self, tags: list[str] = None) -> list[str]:
        """
        发现并注册所有 MCP 工具。
        返回注册成功的工具名列表。
        """
        tags = tags or ["mcp"]
        mcp_tools = await self.client.list_tools()
        registered_names = []

        for mcp_tool in mcp_tools:
            schema   = mcp_tool.input_schema
            required = schema.get("required", [])

            async def _wrapper(**kwargs) -> ToolResult:
                result = await self.client.call_tool(mcp_tool.name, kwargs)
                # MCP CallToolResult 里是 content 列表
                contents = result.get("content", [])
                text_parts = [
                    c.get("text", str(c)) for c in contents if isinstance(c, dict)
                ]
                return ToolResult(
                    content="\n".join(text_parts) if text_parts else str(contents),
                    success=not result.get("isError", False),
                    data={"mcp_result": result},
                )

            tool = Tool(
                name=mcp_tool.name,
                description=f"[MCP] {mcp_tool.description}",
                fn=_wrapper,
                schema=schema,
                required=required,
                tags=tags,
            )
            self.registry.register(tool)
            registered_names.append(mcp_tool.name)

        return registered_names
