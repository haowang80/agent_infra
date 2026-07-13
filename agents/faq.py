from agents.base import BaseAgent
from core.runtime import AgentContext, AgentResult
from mock_llm import mock_answer


class FAQAgent(BaseAgent):
    def __init__(self):
        # 声明本 Agent 依赖的知识库检索工具
        super().__init__(
            name="FAQAgent",
            capabilities=["faq", "general_inquiry"],
            description="处理常见问题咨询（退货、支付、发票等）",
            tools=["search_knowledge_base"],
        )

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # Step 1: 先通过工具检索知识库
        tool_result = await self.execute_tool(
            "search_knowledge_base",
            args={"query": message, "top_k": 2},
        )

        # Step 2: 把检索结果交给 mock LLM 润色成自然语言回答
        # 生产中这里会构造 prompt: system + 检索结果 + 用户问题
        kb_hint = tool_result.content
        resp = await mock_answer("faq", message)

        # 拼接成更具体的回答，体现工具带来的信息增量
        content = f"{resp.content}\n\n[工具检索结果]\n{kb_hint}"

        return AgentResult(
            content=content,
            agent_name=self.name,
            context=context,
            token_usage={"input": resp.input_tokens, "output": resp.output_tokens},
        )
