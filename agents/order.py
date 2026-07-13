import json

from agents.base import BaseAgent
from core.runtime import AgentContext, AgentResult
from mock_llm import mock_answer, mock_extract_entities


class OrderAgent(BaseAgent):
    def __init__(self):
        # 声明本 Agent 依赖的订单/物流工具
        super().__init__(
            name="OrderAgent",
            capabilities=["order_query", "logistics"],
            description="处理订单查询和物流追踪",
            tools=["search_orders", "track_logistics", "get_order_status"],
        )

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # Step 1: 从用户消息中抽取 user_id / order_id
        # 真实场景会用 LLM function calling；这里用 mock_extract_entities 演示
        extract_resp = await mock_extract_entities(message, ["user_id", "order_id"])
        entities = json.loads(extract_resp.content)

        # Step 2: 根据消息关键词决定调用哪个工具
        # 如果提到“物流/快递/到哪了”→ 查物流；否则先查订单列表
        if any(kw in message for kw in ["物流", "快递", "到哪", "轨迹", "派送"]):
            tool_result = await self.execute_tool(
                "track_logistics",
                args={"order_id": entities["order_id"]},
            )
        else:
            tool_result = await self.execute_tool(
                "search_orders",
                args={"user_id": entities["user_id"], "limit": 5},
            )

        # Step 3: 用 mock LLM 生成最终回答（实际会把工具结果注入 prompt）
        resp = await mock_answer("order_query", message)
        content = f"{resp.content}\n\n[工具结果]\n{tool_result.content}"

        return AgentResult(
            content=content,
            agent_name=self.name,
            context=context,
            token_usage={
                "input": resp.input_tokens + extract_resp.input_tokens,
                "output": resp.output_tokens + extract_resp.output_tokens,
            },
        )
