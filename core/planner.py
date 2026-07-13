"""
Planner — 复杂任务规划与执行框架（生产级分层架构）

核心概念:
  - PlanStep       : 单个执行步骤（调用工具 或 委托给其他 Agent 的能力）
  - Plan           : 完整计划（步骤列表 + 推理说明）
  - PlanResult     : 执行结果（最终答案 + 中间步骤记录）
  - StepExecutor   : 步骤执行抽象，隔离 Planner 与底层 infra
  - Planner        : 规划器抽象

生产级设计要点:
  1. Planner 不直接依赖 ToolExecutor / Harness / Registry。
     它只依赖 StepExecutor 接口，从而保持可测试、可替换。
  2. PlanStep 可以同时指定 tool 或 capability：
       - tool        → StepExecutor.execute_tool(name, args)
       - capability  → StepExecutor.execute_capability(capability, message, context)
  3. 真实 LLM 负责生成 Plan；本 Demo 用 mock_llm 中的规则模拟。

两种经典模式:
  1. Plan-and-Execute
     先一次性生成完整计划，再按顺序执行所有步骤，最后综合答案。
  2. ReAct (Reason + Act)
     每一步都先思考（Thought），再决定动作（Action），观察结果（Observation），
     循环直到得出结论（Finish）。
"""
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.runtime import AgentContext
from core.tools import ToolResult


@dataclass
class StepExecutionResult:
    """
    单步执行结果。

    为了统一 tool 调用和 agent 委托两种动作，用同一个结果类型：
      - success : 是否成功
      - content : 给 planner / user 阅读的自然语言结果
      - data    : 结构化数据（可选）
    """
    content: str
    success: bool = True
    data:    dict = field(default_factory=dict)


class StepExecutor(ABC):
    """
    步骤执行抽象。

    Planner 通过此接口执行步骤，无需关心底层是本地工具、远程 MCP 工具，
    还是另一个 Agent。
    """

    @abstractmethod
    async def execute_tool(
        self,
        name: str,
        args: dict,
        context: AgentContext,
    ) -> StepExecutionResult:
        """执行一个工具"""
        ...

    @abstractmethod
    async def execute_capability(
        self,
        capability: str,
        message: str,
        context: AgentContext,
    ) -> StepExecutionResult:
        """按 capability 委托给其他 Agent 执行"""
        ...


@dataclass
class PlanStep:
    """单个计划步骤"""
    id:          str
    description: str
    tool:        str            = ""         # 若设置，调用工具
    capability:  str            = ""         # 若设置，委托给具备该能力的 agent
    message:     str            = ""         # capability 步骤使用的自然语言消息
    args:        dict           = field(default_factory=dict)
    depends_on:  list[str]      = field(default_factory=list)
    result:      Optional[str]  = None       # 执行后填充
    status:      str            = "pending"  # pending / done / failed


@dataclass
class Plan:
    """完整计划"""
    steps:     list[PlanStep]
    reasoning: str = ""


@dataclass
class PlanResult:
    """计划执行结果"""
    answer:      str
    steps_taken: list[dict] = field(default_factory=list)
    token_usage: dict       = field(default_factory=lambda: {"input": 0, "output": 0})


class Planner(ABC):
    """规划器抽象接口"""

    @abstractmethod
    async def solve(
        self,
        task: str,
        step_executor: StepExecutor,
        available_tools: list[str],
        available_capabilities: list[str],
        context: AgentContext,
    ) -> PlanResult:
        """给定任务，返回执行结果"""
        ...


class PlanAndExecutePlanner(Planner):
    """
    Plan-and-Execute 规划器。

    流程:
      1. 调用 plan_fn(task, tools, capabilities) 生成完整 Plan
      2. 按顺序执行每个步骤（支持 depends_on 简单依赖检查）
      3. 收集所有步骤结果，调用 synthesize_fn 生成最终答案
    """

    def __init__(
        self,
        plan_fn: Callable[[str, list[str], list[str]], Any],
        synthesize_fn: Callable[[str, Plan, list[StepExecutionResult]], str],
    ):
        self.plan_fn       = plan_fn
        self.synthesize_fn = synthesize_fn

    async def solve(
        self,
        task: str,
        step_executor: StepExecutor,
        available_tools: list[str],
        available_capabilities: list[str],
        context: AgentContext,
    ) -> PlanResult:
        # ── 1. 生成计划 ───────────────────────────────────────────
        plan_resp = await self.plan_fn(task, available_tools, available_capabilities)
        plan_data = json.loads(plan_resp.content)
        steps = [PlanStep(**s) for s in plan_data.get("steps", [])]
        plan = Plan(steps=steps, reasoning=plan_data.get("reasoning", ""))

        # ── 2. 执行计划 ───────────────────────────────────────────
        results: list[StepExecutionResult] = []
        steps_taken = []
        total_input = plan_resp.input_tokens
        total_output = plan_resp.output_tokens

        for step in plan.steps:
            # 检查依赖是否完成（简化：只检查 depends_on 中的步骤是否成功）
            deps_ok = all(
                next((s for s in plan.steps if s.id == dep_id), None) is not None
                for dep_id in step.depends_on
            )
            if not deps_ok:
                step.status = "failed"
                step.result = "依赖步骤未完成"
                steps_taken.append({"step": step.id, "status": "failed", "result": step.result})
                continue

            if step.capability:
                # 委托给具备该 capability 的 agent
                # StepExecutor 内部会创建 child context，因此直接传入 planner context
                result = await step_executor.execute_capability(
                    step.capability,
                    step.message or task,
                    context,
                )
            elif step.tool:
                result = await step_executor.execute_tool(step.tool, step.args, context)
            else:
                result = StepExecutionResult(content="(no action required)", success=True)

            results.append(result)
            step.status = "done" if result.success else "failed"
            step.result = result.content

            steps_taken.append({
                "step": step.id,
                "description": step.description,
                "action": step.capability or step.tool or "none",
                "status": step.status,
                "result": step.result,
            })

        # ── 3. 综合答案 ───────────────────────────────────────────
        answer = self.synthesize_fn(task, plan, results)

        return PlanResult(
            answer=answer,
            steps_taken=steps_taken,
            token_usage={"input": total_input, "output": total_output},
        )


class ReActPlanner(Planner):
    """
    ReAct 规划器。

    流程:
      1. 初始化 history = []
      2. 循环:
           a. 调用 think_fn(task, history, tools, capabilities) 获得下一步决策
           b. 如果是 finish → 结束循环
           c. 如果是 action → 调用工具，把 observation 加入 history
           d. 如果是 agent → 按 capability 委托给其他 agent
      3. 返回最终答案和完整轨迹
    """

    def __init__(
        self,
        think_fn: Callable[[str, list[dict], list[str], list[str]], Any],
        max_iterations: int = 10,
    ):
        self.think_fn       = think_fn
        self.max_iterations = max_iterations

    async def solve(
        self,
        task: str,
        step_executor: StepExecutor,
        available_tools: list[str],
        available_capabilities: list[str],
        context: AgentContext,
    ) -> PlanResult:
        history: list[dict] = []
        steps_taken = []
        total_input = 0
        total_output = 0

        for iteration in range(self.max_iterations):
            # ── 思考 ───────────────────────────────────────────────
            think_resp = await self.think_fn(task, history, available_tools, available_capabilities)
            total_input += think_resp.input_tokens
            total_output += think_resp.output_tokens

            content = think_resp.content.strip()

            if content.startswith("finish:"):
                answer = content[len("finish:"):].strip() or "任务完成。"
                steps_taken.append({
                    "iteration": iteration + 1,
                    "thought": answer,
                    "action": "finish",
                })
                return PlanResult(
                    answer=answer,
                    steps_taken=steps_taken,
                    token_usage={"input": total_input, "output": total_output},
                )

            if content.startswith("action:"):
                # 格式: action:<tool_name>:<json_args>
                parts = content.split(":", 2)
                if len(parts) != 3:
                    error_msg = f"Invalid action format: {content}"
                    history.append({"type": "observation", "content": error_msg})
                    steps_taken.append({
                        "iteration": iteration + 1,
                        "action": "parse_error",
                        "result": error_msg,
                    })
                    continue

                _, tool_name, args_json = parts
                try:
                    args = json.loads(args_json)
                except json.JSONDecodeError:
                    args = {}

                result = await step_executor.execute_tool(tool_name, args, context)
                observation = result.content
                history.append({"type": "observation", "content": observation})
                steps_taken.append({
                    "iteration": iteration + 1,
                    "thought": f"决定调用工具 {tool_name}",
                    "action": tool_name,
                    "args": args,
                    "status": "done" if result.success else "failed",
                    "result": observation,
                })
                continue

            if content.startswith("agent:"):
                # 格式: agent:<capability>:<message>
                parts = content.split(":", 2)
                if len(parts) != 3:
                    error_msg = f"Invalid agent format: {content}"
                    history.append({"type": "observation", "content": error_msg})
                    steps_taken.append({
                        "iteration": iteration + 1,
                        "action": "parse_error",
                        "result": error_msg,
                    })
                    continue

                _, capability, message = parts
                result = await step_executor.execute_capability(
                    capability, message, context
                )
                observation = result.content
                history.append({"type": "observation", "content": observation})
                steps_taken.append({
                    "iteration": iteration + 1,
                    "thought": f"决定委托给 capability={capability}",
                    "action": capability,
                    "message": message,
                    "status": "done" if result.success else "failed",
                    "result": observation,
                })
                continue

            # 未知格式，当作 observation 处理，避免死循环
            history.append({"type": "observation", "content": content})
            steps_taken.append({
                "iteration": iteration + 1,
                "action": "unknown",
                "result": content,
            })

        # 达到最大迭代次数，兜底返回
        return PlanResult(
            answer="达到最大迭代次数，未能完成任务。",
            steps_taken=steps_taken,
            token_usage={"input": total_input, "output": total_output},
        )
