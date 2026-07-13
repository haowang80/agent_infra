import re

from agents.base import BaseAgent
from core.memory import MemoryScope
from core.runtime import AgentContext, AgentResult
from mock_llm import mock_answer


class FAQAgent(BaseAgent):
    def __init__(self):
        # 声明本 Agent 依赖的知识库检索工具和记忆工具
        super().__init__(
            name="FAQAgent",
            capabilities=["faq", "general_inquiry"],
            description="处理常见问题咨询（退货、支付、发票等）",
            tools=["search_knowledge_base"],
        )

    @staticmethod
    def _extract_address(message: str) -> str:
        """从消息中提取地址/城市，Demo 用简单正则。"""
        for sep in ["地址是", "住在", "地址"]:
            if sep in message:
                part = message.split(sep)[-1]
                # 取第一个连续非标点片段
                m = re.search(r"([^，。！？,\.!?]+)", part)
                if m:
                    return m.group(1).strip()
        return message

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # Step 1: 先通过工具检索知识库
        tool_result = await self.execute_tool(
            "search_knowledge_base",
            args={"query": message, "top_k": 2},
        )

        # Step 2: 尝试记忆用户偏好
        # 简单规则：用户提到“我住在/地址是/我的地址/偏好”时，保存到 session 记忆
        if any(kw in message for kw in ["我住在", "地址是", "我的地址", "偏好"]):
            address = self._extract_address(message)
            await self.remember(
                key="address",
                value=address,
                scope=MemoryScope.SESSION,
                scope_id=context.session_id,
            )

        # Step 3: 检索相关记忆，用于个性化回答
        # 同时检索“地址”和“偏好”两类记忆
        memory_items = []
        for query in ["地址", "偏好"]:
            items = await self.recall(
                query=query,
                scope=MemoryScope.SESSION,
                scope_id=context.session_id,
                top_k=3,
            )
            memory_items.extend(items)
        memory_hint = ""
        if memory_items:
            memory_hint = "\n[记忆]\n" + "\n".join(
                f"- {item.key}: {item.value}" for item in memory_items
            )

        # Step 4: 生成回答
        resp = await mock_answer("faq", message)
        content = f"{resp.content}\n\n[工具检索结果]\n{tool_result.content}{memory_hint}"

        return AgentResult(
            content=content,
            agent_name=self.name,
            context=context,
            token_usage={"input": resp.input_tokens, "output": resp.output_tokens},
        )
