import json

from agents.base import BaseAgent
from core.runtime import AgentContext, AgentResult
from mock_llm import mock_answer, mock_extract_entities


class ComplaintAgent(BaseAgent):
    def __init__(self):
        # 声明本 Agent 依赖的退款/工单工具
        super().__init__(
            name="ComplaintAgent",
            capabilities=["complaint", "refund"],
            description="处理用户投诉和退款申请",
            tools=["calculate_refund", "create_complaint_ticket"],
        )

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # Step 1: 抽取关键实体
        extract_resp = await mock_extract_entities(
            message, ["user_id", "order_id", "reason", "issue"]
        )
        entities = json.loads(extract_resp.content)

        # Step 2: 根据意图组合工具调用
        # 提到“退款”→ 计算退款金额；提到“投诉/坏了/质量差”→ 创建工单
        pieces = []

        if any(kw in message for kw in ["退款", "退钱", "退掉"]):
            refund_result = await self.execute_tool(
                "calculate_refund",
                args={"order_id": entities["order_id"], "reason": entities["reason"]},
            )
            pieces.append(refund_result.content)

        if any(kw in message for kw in ["投诉", "坏了", "质量差", "不满意", "赔偿"]):
            ticket_result = await self.execute_tool(
                "create_complaint_ticket",
                args={
                    "user_id": entities["user_id"],
                    "order_id": entities["order_id"],
                    "issue": entities["issue"],
                },
            )
            pieces.append(ticket_result.content)

        # Step 3: 生成自然语言回复
        resp = await mock_answer("complaint", message)
        tool_summary = "\n".join(pieces) if pieces else "已记录您的反馈。"
        content = f"{resp.content}\n\n[工具结果]\n{tool_summary}"

        return AgentResult(
            content=content,
            agent_name=self.name,
            context=context,
            token_usage={
                "input": resp.input_tokens + extract_resp.input_tokens,
                "output": resp.output_tokens + extract_resp.output_tokens,
            },
        )
