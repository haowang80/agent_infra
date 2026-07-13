"""
RouterAgent — Multi-agent 架构的调度核心

职责:
  1. 意图分类 (调用 mock LLM)
  2. 能力路由 (通过 Registry 发现目标 agent，不硬编码)
  3. 子调用 (通过 Harness 执行，context.child() 传播 trace)

关键设计:
  - RouterAgent 只报告自己的分类 token 消耗
  - 子 agent 的消耗由 billing hook 独立记录
  - 新增业务 agent 只需 registry.register()，无需改 router 代码
"""
from agents.base import BaseAgent
from core.runtime import AgentContext, AgentResult
from mock_llm import mock_classify_intent


class RouterAgent(BaseAgent):
    def __init__(self, registry, harness):
        super().__init__(
            name="RouterAgent",
            capabilities=["routing"],
            description="意图分类 + 能力路由",
        )
        self.registry = registry
        self.harness  = harness

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # ── Step 1: 意图分类 ──────────────────────────────────────
        intent_resp = await mock_classify_intent(message)
        intent      = intent_resp.content

        # ── Step 2: Registry 发现 — 按能力，不按名字 ─────────────
        target = self.registry.discover(intent)

        if target is None:
            print(f"  [router] no agent for '{intent}', fallback → faq")
            target = self.registry.discover("faq")
            intent = "faq"

        print(f"  [router] intent={intent!r:14} → {target.name}")

        # ── Step 3: 通过 Harness 执行子 Agent ────────────────────
        #   context.child() 保持 trace_id，生成新 span_id，parent 指向当前
        child_ctx  = context.child()
        sub_result = await self.harness.run(target, message, child_ctx)

        return AgentResult(
            content=f"[via {target.name}] {sub_result.content}",
            agent_name=self.name,
            context=context,
            # 只报告自己的分类消耗，子 agent 由 billing hook 独立记录
            token_usage={
                "input":  intent_resp.input_tokens,
                "output": intent_resp.output_tokens,
            },
        )
