"""
tools/ — 业务工具集合

每个模块是一组领域工具函数，通过 register_tools() 统一注册到 ToolRegistry。
这样 Agent 可以按需声明工具依赖，而不用关心工具内部实现。
"""
from functools import partial

from core.memory import MemoryStore
from core.tools import Tool, ToolRegistry

from .order_tools import search_orders, track_logistics, get_order_status
from .faq_tools import search_knowledge_base
from .complaint_tools import calculate_refund, create_complaint_ticket
from .memory_tools import save_memory, recall_memory


def register_tools(registry: ToolRegistry, memory_store: MemoryStore = None) -> None:
    """
    注册全部示例工具到传入的 ToolRegistry。
    实际项目中，也可以按模块分批注册。
    """
    # ── 订单类工具 ─────────────────────────────────────────────
    registry.register(Tool(
        name="search_orders",
        description="根据用户 ID 或手机号查询历史订单列表",
        fn=search_orders,
        schema={
            "type": "object",
            "properties": {
                "user_id": {"type": "string", "description": "用户 ID"},
                "phone":   {"type": "string", "description": "手机号"},
                "limit":   {"type": "integer", "description": "返回条数，默认 5"},
            },
        },
        required=["user_id"],
        tags=["order", "read"],
    ))

    registry.register(Tool(
        name="track_logistics",
        description="根据订单号查询物流轨迹",
        fn=track_logistics,
        schema={
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "订单号"},
            },
        },
        required=["order_id"],
        tags=["order", "logistics", "read"],
    ))

    registry.register(Tool(
        name="get_order_status",
        description="查询订单当前状态",
        fn=get_order_status,
        schema={
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "订单号"},
            },
        },
        required=["order_id"],
        tags=["order", "read"],
    ))

    # ── FAQ 类工具 ─────────────────────────────────────────────
    registry.register(Tool(
        name="search_knowledge_base",
        description="在客服知识库中检索与问题相关的答案",
        fn=search_knowledge_base,
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "用户问题"},
                "top_k": {"type": "integer", "description": "返回最相关的 K 条"},
            },
        },
        required=["query"],
        tags=["faq", "knowledge", "read"],
    ))

    # ── 投诉/退款类工具 ────────────────────────────────────────
    registry.register(Tool(
        name="calculate_refund",
        description="根据订单号和退款原因计算可退款金额",
        fn=calculate_refund,
        schema={
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "订单号"},
                "reason":   {"type": "string", "description": "退款原因"},
            },
        },
        required=["order_id"],
        tags=["complaint", "refund", "read"],
    ))

    registry.register(Tool(
        name="create_complaint_ticket",
        description="创建投诉工单",
        fn=create_complaint_ticket,
        schema={
            "type": "object",
            "properties": {
                "user_id": {"type": "string", "description": "用户 ID"},
                "order_id": {"type": "string", "description": "订单号"},
                "issue":   {"type": "string", "description": "问题描述"},
            },
        },
        required=["user_id", "issue"],
        tags=["complaint", "write"],
    ))

    # ── 记忆类工具 ─────────────────────────────────────────────
    # 使用 functools.partial 把 memory_store 绑定到工具函数
    # 这样 Agent 调用时无需关心 store 从哪来
    if memory_store is not None:
        registry.register(Tool(
            name="save_memory",
            description="保存一条记忆，例如用户偏好或中间决策",
            fn=partial(save_memory, store=memory_store),
            schema={
                "type": "object",
                "properties": {
                    "key":     {"type": "string", "description": "记忆键"},
                    "value":   {"type": "string", "description": "记忆值"},
                    "scope":   {"type": "string", "description": "作用域: session/user/global"},
                    "scope_id":{"type": "string", "description": "作用域 ID，例如 session_id 或 user_id"},
                },
            },
            required=["key", "value"],
            tags=["memory", "write"],
        ))

        registry.register(Tool(
            name="recall_memory",
            description="检索与 query 相关的历史记忆",
            fn=partial(recall_memory, store=memory_store),
            schema={
                "type": "object",
                "properties": {
                    "query":   {"type": "string", "description": "检索关键词"},
                    "scope":   {"type": "string", "description": "作用域: session/user/global"},
                    "scope_id":{"type": "string", "description": "作用域 ID"},
                    "top_k":   {"type": "integer", "description": "返回条数"},
                },
            },
            required=["query"],
            tags=["memory", "read"],
        ))
