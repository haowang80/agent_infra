"""
Memory Tools — 让 Agent 能够保存和读取记忆

这两个工具把 MemoryStore 暴露给 Agent：
  - save_memory   : 存储事实（偏好、决策、中间结果）
  - recall_memory : 检索相关历史事实

注意：工具本身不持有 MemoryStore，而是通过调用方传入的 store 参数访问。
在 Tool 包装时，会把当前 store 注入为默认参数。
"""
from core.memory import MemoryItem, MemoryScope, MemoryStore
from core.tools import ToolResult


async def save_memory(
    key: str,
    value: str,
    scope: str = "session",
    scope_id: str = "",
    store: MemoryStore = None,
) -> ToolResult:
    """
    保存一条记忆。

    scope 可选值:
      - session : 仅当前会话可见（默认）
      - user    : 同一用户跨会话可见
      - global  : 所有会话共享
    """
    if store is None:
        return ToolResult(content="Memory store not configured", success=False)

    if scope not in (MemoryScope.SESSION, MemoryScope.USER, MemoryScope.GLOBAL):
        return ToolResult(content=f"Invalid memory scope: {scope}", success=False)

    await store.save(key, value, scope=scope, scope_id=scope_id)
    return ToolResult(
        content=f"已保存记忆 [{scope}:{scope_id}] {key} = {value}",
        success=True,
        data={"key": key, "value": value, "scope": scope, "scope_id": scope_id},
    )


async def recall_memory(
    query: str,
    scope: str = "session",
    scope_id: str = "",
    top_k: int = 5,
    store: MemoryStore = None,
) -> ToolResult:
    """检索与 query 相关的记忆。"""
    if store is None:
        return ToolResult(content="Memory store not configured", success=False)

    items: list[MemoryItem] = await store.recall(
        query, scope=scope, scope_id=scope_id, top_k=top_k
    )

    if not items:
        return ToolResult(
            content="未找到相关记忆。",
            success=True,
            data={"hits": []},
        )

    lines = [f"- {item.key}: {item.value}" for item in items]
    return ToolResult(
        content="找到以下相关记忆：\n" + "\n".join(lines),
        success=True,
        data={"hits": [{"key": i.key, "value": i.value} for i in items]},
    )
