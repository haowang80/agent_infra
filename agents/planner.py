"""
PlannerAgent — 生产级复杂任务规划 Agent

职责:
  - 接收一个复杂任务（需要多个 Agent / 工具协作才能完成）
  - 调用 Planner 生成并执行计划
  - 计划步骤可以调用工具，也可以按 capability 委托给其他 Agent
  - 返回最终综合答案

生产级设计要点:
  1. PlannerAgent 持有 Harness + Registry + ToolExecutor。
  2. 通过 AgentStepExecutor 把这三者统一成 Planner 所需的 StepExecutor 接口。
  3. 因此 Planner 无需关心底层是工具还是 Agent，实现了解耦。
  4. 每个 capability 步骤通过 Registry.discover() 找到目标 Agent，
     再通过 Harness.run() 执行，自动继承 tracing、billing、circuit-breaker。

架构层级:
  User → RouterAgent → PlannerAgent → (ToolExecutor / Other Agents)
"""
from agents.base import BaseAgent
from core.harness import Harness
from core.planner import (
    Planner,
    PlanResult,
    StepExecutionResult,
    StepExecutor,
)
from core.registry import AgentRegistry
from core.runtime import AgentContext, AgentResult
from core.tools import ToolExecutor


class AgentStepExecutor(StepExecutor):
    """
    把 ToolExecutor + Harness + Registry 包装成 Planner 可用的 StepExecutor。

    这是 Planner 与 infra 层之间的适配器：
      - execute_tool       : 直接调用本地/MCP工具
      - execute_capability : 按 capability 发现 agent 并通过 Harness 执行
    """

    def __init__(
        self,
        tool_executor: ToolExecutor,
        harness: Harness,
        registry: AgentRegistry,
    ):
        self.tool_executor = tool_executor
        self.harness       = harness
        self.registry      = registry

    async def execute_tool(
        self,
        name: str,
        args: dict,
        context: AgentContext,
    ) -> StepExecutionResult:
        result = await self.tool_executor.execute(name, args)
        return StepExecutionResult(
            content=result.content,
            success=result.success,
            data=result.data,
        )

    async def execute_capability(
        self,
        capability: str,
        message: str,
        context: AgentContext,
    ) -> StepExecutionResult:
        target = self.registry.discover(capability)
        if target is None:
            return StepExecutionResult(
                content=f"No agent found for capability '{capability}'",
                success=False,
                data={"error": "capability_not_found"},
            )

        # 通过 Harness 执行子 Agent：自动获得 trace/billing/circuit-breaker
        result = await self.harness.run(target, message, context.child())
        return StepExecutionResult(
            content=result.content,
            success=result.status.value != "error",
            data={"agent_name": result.agent_name},
        )


class PlannerAgent(BaseAgent):
    """
    规划型 Agent — 生产级实现。

    使用示例:
        planner = PlanAndExecutePlanner(plan_fn=mock_create_plan, synthesize_fn=...)
        agent = PlannerAgent(
            planner=planner,
            tool_executor=tool_executor,
            harness=harness,
            registry=registry,
            available_tools=["get_weather"],
            available_capabilities=["weather_query", "order_query"],
        )
        result = await agent._run("我要出差去北京，查天气并看看订单发货了没", ctx)
    """

    def __init__(
        self,
        planner: Planner,
        tool_executor: ToolExecutor,
        harness: Harness,
        registry: AgentRegistry,
        available_tools: list[str],
        available_capabilities: list[str],
        name: str = "PlannerAgent",
    ):
        super().__init__(
            name=name,
            capabilities=["planning", "complex_task"],
            description="复杂任务规划与执行 Agent，支持 Plan-and-Execute 和 ReAct 模式",
        )
        self.planner               = planner
        self.tool_executor         = tool_executor
        self.harness               = harness
        self.registry              = registry
        self.available_tools       = available_tools
        self.available_capabilities = available_capabilities

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # 构建步骤执行器
        step_executor = AgentStepExecutor(
            tool_executor=self.tool_executor,
            harness=self.harness,
            registry=self.registry,
        )

        # 调用 Planner 完成复杂任务
        plan_result: PlanResult = await self.planner.solve(
            task=message,
            step_executor=step_executor,
            available_tools=self.available_tools,
            available_capabilities=self.available_capabilities,
            context=context,
        )

        # 构造可读的执行轨迹
        trajectory = self._format_trajectory(plan_result)
        final_content = f"{plan_result.answer}\n\n[执行轨迹]\n{trajectory}"

        return AgentResult(
            content=final_content,
            agent_name=self.name,
            context=context,
            token_usage=plan_result.token_usage,
        )

    @staticmethod
    def _format_trajectory(plan_result: PlanResult) -> str:
        lines = []
        for i, step in enumerate(plan_result.steps_taken, 1):
            if "iteration" in step:
                # ReAct 格式
                lines.append(
                    f"  Step {i}: [{step.get('action', 'think')}] "
                    f"{step.get('thought', step.get('result', ''))[:60]}"
                )
            else:
                # Plan-and-Execute 格式
                lines.append(
                    f"  Step {i}: [{step.get('step', '?')}] {step.get('description', '')} "
                    f"({step.get('action', 'none')}) → {step.get('status', '')}"
                )
        return "\n".join(lines) if lines else "  (no steps recorded)"
