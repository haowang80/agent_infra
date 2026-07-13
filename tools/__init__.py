"""
tools/ — 业务工具集合

每个模块是一组领域工具函数，通过 register_tools() 统一注册到 ToolRegistry。
这样 Agent 可以按需声明工具依赖，而不用关心工具内部实现。
"""
from core.tools import Tool, ToolRegistry

from .order_tools import search_orders, track_logistics, get_order_status
from .faq_tools import search_knowledge_base
from .complaint_tools import calculate_refund, create_complaint_ticket


def register_tools(registry: ToolRegistry) -> None:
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
