"""
Complaint Tools — 投诉与退款相关工具

模拟售后系统中的退款计算和工单创建。
"""
import asyncio
import uuid
from core.tools import ToolResult


# 模拟订单金额表（与 order_tools 中的数据保持一致）
_ORDER_AMOUNTS = {
    "2024A001": 299.0,
    "2024A002": 59.0,
    "2024B001": 1299.0,
}


async def calculate_refund(order_id: str, reason: str = "") -> ToolResult:
    """
    根据订单号计算可退款金额。
    规则：已发货订单退 90%，未发货订单全额退，已签收不支持自动退。
    """
    await asyncio.sleep(0.07)

    amount = _ORDER_AMOUNTS.get(order_id)
    if amount is None:
        return ToolResult(
            content=f"未找到订单 {order_id}，无法计算退款。",
            success=False,
            data={"order_id": order_id},
        )

    # 简化规则：根据 order_id 最后一位判断状态
    if order_id.endswith("2"):  # delivered
        refund_amount = 0.0
        note = "订单已签收，不支持自动退款，请转人工审核。"
    elif order_id.endswith("1"):  # shipped
        refund_amount = amount * 0.9
        note = "订单已发货，扣除运费后退还 90%。"
    else:  # pending
        refund_amount = amount
        note = "订单未发货，支持全额退款。"

    return ToolResult(
        content=f"订单 {order_id} 可退款金额：¥{refund_amount:.2f}。{note}",
        success=True,
        data={
            "order_id": order_id,
            "original_amount": amount,
            "refund_amount": refund_amount,
            "reason": reason,
            "note": note,
        },
    )


async def create_complaint_ticket(user_id: str, issue: str, order_id: str = "") -> ToolResult:
    """
    创建投诉工单。
    """
    await asyncio.sleep(0.10)

    ticket_id = f"CMP{uuid.uuid4().hex[:8].upper()}"
    return ToolResult(
        content=f"已为您创建投诉工单 {ticket_id}，专属客服将在 2 小时内联系您。",
        success=True,
        data={
            "ticket_id": ticket_id,
            "user_id": user_id,
            "order_id": order_id,
            "issue": issue,
            "status": "open",
        },
    )
