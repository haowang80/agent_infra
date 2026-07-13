"""
Order Tools — 订单与物流相关工具

这些函数模拟调用后端订单服务 / 物流服务。
真实项目中，这里会替换为对数据库、RPC 或 HTTP API 的调用。
"""
import asyncio
from core.tools import ToolResult


# 模拟订单数据库
_ORDER_DB = {
    "U1001": [
        {"order_id": "2024A001", "amount": 299.0, "status": "shipped", "created_at": "2024-06-01"},
        {"order_id": "2024A002", "amount": 59.0,  "status": "delivered", "created_at": "2024-06-10"},
    ],
    "U1002": [
        {"order_id": "2024B001", "amount": 1299.0, "status": "pending", "created_at": "2024-06-15"},
    ],
}

# 模拟物流数据库
_LOGISTICS_DB = {
    "2024A001": [
        {"time": "2024-06-02 09:00", "event": "已揽收"},
        {"time": "2024-06-02 20:00", "event": "运输中，离开上海转运中心"},
        {"time": "2024-06-03 08:00", "event": "到达北京转运中心"},
        {"time": "2024-06-03 14:00", "event": "派送中"},
    ],
    "2024A002": [
        {"time": "2024-06-11 10:00", "event": "已签收"},
    ],
}


async def search_orders(user_id: str, phone: str = "", limit: int = 5) -> ToolResult:
    """
    根据 user_id 查询历史订单。
    模拟 80ms 的网络延迟。
    """
    await asyncio.sleep(0.08)

    orders = _ORDER_DB.get(user_id, [])
    if not orders:
        return ToolResult(
            content=f"未找到用户 {user_id} 的订单记录。",
            success=True,
            data={"orders": [], "count": 0},
        )

    # 简单限制条数
    orders = orders[:limit]
    lines = [f"订单 {o['order_id']} | ¥{o['amount']} | {o['status']} | {o['created_at']}" for o in orders]

    return ToolResult(
        content=f"为用户 {user_id} 找到 {len(orders)} 笔订单：\n" + "\n".join(lines),
        success=True,
        data={"orders": orders, "count": len(orders)},
    )


async def track_logistics(order_id: str) -> ToolResult:
    """
    查询订单物流轨迹。
    """
    await asyncio.sleep(0.08)

    events = _LOGISTICS_DB.get(order_id)
    if events is None:
        return ToolResult(
            content=f"未找到订单 {order_id} 的物流信息，请确认订单号。",
            success=False,
            data={"order_id": order_id, "events": []},
        )

    lines = [f"{e['time']}  {e['event']}" for e in events]
    return ToolResult(
        content=f"订单 {order_id} 物流轨迹：\n" + "\n".join(lines),
        success=True,
        data={"order_id": order_id, "events": events},
    )


async def get_order_status(order_id: str) -> ToolResult:
    """
    查询订单当前状态。
    """
    await asyncio.sleep(0.05)

    for user_orders in _ORDER_DB.values():
        for o in user_orders:
            if o["order_id"] == order_id:
                return ToolResult(
                    content=f"订单 {order_id} 当前状态：{o['status']}（金额 ¥{o['amount']}）",
                    success=True,
                    data={"order_id": order_id, "status": o["status"], "amount": o["amount"]},
                )

    return ToolResult(
        content=f"未找到订单 {order_id}。",
        success=False,
        data={"order_id": order_id},
    )
