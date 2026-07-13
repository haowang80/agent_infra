"""
demo.py — 智能客服系统完整演示

展示的 infra 概念:
  场景 1  FAQ 查询       → Registry 能力路由 + Tool 调用 + Trace 树 + Billing
  场景 2  订单查询       → 同上，不同路由分支
  场景 3  投诉退款       → 同上
  场景 4  Circuit Breaker → 模拟 agent 故障 + 熔断保护
  场景 5  并行扇出       → runtime.execute_parallel()
  场景 6  工具参数校验   → 错误入参被 ToolExecutor 拦截
  场景 7  MCP 外部工具   → 通过 stdio 连接 MCP Server 并调用远程工具
  场景 8  Memory 记忆    → 跨轮次保存/检索用户偏好
  场景 9  Semantic Memory → 基于向量相似度的语义检索
  场景 10 Planner        → 复杂任务拆解（Plan-and-Execute / ReAct）

运行: python demo.py
依赖: Python 3.11+，无第三方包
"""
import asyncio
import sys

from core.runtime    import AgentRuntime, AgentContext
from core.registry   import AgentRegistry, HealthStatus
from core.harness    import Harness
from core.monitoring import Tracer
from core.billing    import BillingTracker
from core.memory           import MemoryScope, InMemoryMemoryStore
from core.semantic_memory  import SemanticMemoryStore, MockEmbeddingProvider
from core.tools            import ToolRegistry, ToolExecutor
from core.mcp        import MCPClient, StdioMCPTransport, MCPAdapter
from core.planner    import PlanAndExecutePlanner, ReActPlanner

from agents.faq       import FAQAgent
from agents.order     import OrderAgent
from agents.complaint import ComplaintAgent
from agents.weather   import WeatherAgent
from agents.router    import RouterAgent
from agents.planner   import PlannerAgent

from tools import register_tools
from mock_llm import mock_create_plan, mock_react_think


# ══════════════════════════════════════════════════════════════════
#  Bootstrap — 初始化所有 infra 组件
# ══════════════════════════════════════════════════════════════════

async def bootstrap():
    runtime  = AgentRuntime(max_retries=1, timeout=10.0)
    registry = AgentRegistry()
    harness  = Harness(runtime)
    tracer   = Tracer()
    billing  = BillingTracker(session_budget_usd=0.50)

    # ── 初始化 Memory Store ──────────────────────────────────────
    print("[ 1/6  Memory: 初始化记忆存储 ]")
    memory_store = InMemoryMemoryStore()

    # ── 注册本地 Tools ───────────────────────────────────────────
    print("\n[ 2/6  ToolRegistry: 注册本地 Tools ]")
    tool_registry = ToolRegistry()
    register_tools(tool_registry, memory_store=memory_store)
    tool_executor = ToolExecutor(tool_registry, default_timeout=5.0)

    # ── 挂载 Hooks (Harness Engineering) ────────────────────────
    # 关键: tracing / billing 逻辑完全与 agent 代码解耦
    # 通过 hook 注入，不修改任何 agent 代码即可添加横切关注点

    print("\n[ 3/6  Harness: 注册 Hooks ]")

    async def hook_trace_pre(agent, message, context):
        tracer.start_span(context, agent.name)

    async def hook_trace_post(agent, result):
        tracer.end_span(result.context, status="ok")

    async def hook_trace_error(agent, error, context):
        tracer.end_span(context, status="error")

    async def hook_billing_post(agent, result):
        billing.record(
            agent_name=result.agent_name,
            session_id=result.context.session_id,
            input_tokens=result.token_usage["input"],
            output_tokens=result.token_usage["output"],
        )

    harness.add_hook("pre_execute",  hook_trace_pre)
    harness.add_hook("post_execute", hook_trace_post)
    harness.add_hook("on_error",     hook_trace_error)
    harness.add_hook("post_execute", hook_billing_post)

    # ── 连接 MCP Server ──────────────────────────────────────────
    # MCP (Model Context Protocol) 允许外部服务以标准协议暴露工具。
    # 这里通过 stdio 启动一个 demo MCP Server，把其工具镜像到本地 ToolRegistry。
    print("\n[ 4/6  MCP: 连接外部 MCP Server ]")
    mcp_transport = StdioMCPTransport([sys.executable, "mcp_servers/weather_server.py"])
    mcp_client    = MCPClient(mcp_transport)
    await mcp_client.initialize()

    mcp_adapter = MCPAdapter(mcp_client, tool_registry)
    await mcp_adapter.register_mcp_tools(tags=["mcp", "external"])

    # ── 注册业务 Agents ──────────────────────────────────────────
    # 注意: WeatherAgent 依赖 MCP 工具 get_weather，因此必须在 MCP 连接完成后注册
    print("\n[ 5/6  Registry: 注册 Agents ]")
    faq_agent       = FAQAgent()
    order_agent     = OrderAgent()
    complaint_agent = ComplaintAgent()
    weather_agent   = WeatherAgent()

    # 把 ToolExecutor 和 MemoryStore 注入到每个业务 Agent
    # Agent 在 __init__ 中声明了 tools=[...]，注入时会校验工具是否存在
    for agent in [faq_agent, order_agent, complaint_agent, weather_agent]:
        agent.set_tool_executor(tool_executor)
        agent.set_memory_store(memory_store)
        registry.register(agent)

    # ── 构建 RouterAgent ─────────────────────────────────────────
    print("\n[ 6/6  RouterAgent: 初始化 ]")
    router = RouterAgent(registry, harness)

    # ── 构建 PlannerAgent（支持两种规划策略）─────────────────────
    # 生产级设计：PlannerAgent 持有 Harness + Registry + ToolExecutor，
    # 可以按 capability 把子任务委托给其他 Agent，也可以直接调用工具。
    planner_tools = ["get_weather", "get_order_status", "search_orders"]
    planner_capabilities = ["weather_query", "order_query", "faq"]

    plan_and_execute_planner = PlanAndExecutePlanner(
        plan_fn=mock_create_plan,
        synthesize_fn=lambda task, plan, results: (
            f"根据计划执行结果：{'；'.join(r.content for r in results if r.success)}。"
            f"已为您完成“{task}”的相关查询。"
        ),
    )
    pe_agent = PlannerAgent(
        name="PlannerAgent(PE)",
        planner=plan_and_execute_planner,
        tool_executor=tool_executor,
        harness=harness,
        registry=registry,
        available_tools=planner_tools,
        available_capabilities=planner_capabilities,
    )
    registry.register(pe_agent)

    react_planner = ReActPlanner(think_fn=mock_react_think, max_iterations=5)
    react_agent = PlannerAgent(
        name="PlannerAgent(ReAct)",
        planner=react_planner,
        tool_executor=tool_executor,
        harness=harness,
        registry=registry,
        available_tools=planner_tools,
        available_capabilities=planner_capabilities,
    )
    registry.register(react_agent)

    return harness, router, registry, tracer, billing, runtime, \
           faq_agent, order_agent, complaint_agent, weather_agent, \
           tool_executor, mcp_client, memory_store, pe_agent, react_agent


# ══════════════════════════════════════════════════════════════════
#  Helper
# ══════════════════════════════════════════════════════════════════

async def run_query(label: str, message: str, harness, router, tracer, billing):
    sep = "═" * 56
    print(f"\n{sep}")
    print(f"  {label}")
    print(f"  用户: {message}")
    print(sep)

    ctx    = AgentContext()
    result = await harness.run(router, message, ctx)

    print(f"\n  回复: {result.content}")
    tracer.print_trace(ctx.trace_id)
    billing.print_report(session_id=ctx.session_id)


# ══════════════════════════════════════════════════════════════════
#  场景
# ══════════════════════════════════════════════════════════════════

async def main():
    print("\n" + "═" * 56)
    print("  Agent Infra Demo — 智能客服系统")
    print("═" * 56)

    harness, router, registry, tracer, billing, runtime, \
        faq_agent, order_agent, complaint_agent, weather_agent, \
        tool_executor, mcp_client, memory_store, pe_agent, react_agent = await bootstrap()

    # ── 场景 1-3: 基础路由 ───────────────────────────────────────
    scenarios = [
        ("场景 1  FAQ 查询",   "你们的退货政策是什么？"),
        ("场景 2  订单查询",   "我的订单什么时候发货，帮我查一下物流"),
        ("场景 3  投诉退款",   "这个商品坏了，我要投诉，申请退款"),
    ]

    for label, msg in scenarios:
        await run_query(label, msg, harness, router, tracer, billing)
        await asyncio.sleep(0.05)

    # ── 场景 4: Circuit Breaker 熔断 ─────────────────────────────
    print(f"\n{'═'*56}")
    print("  场景 4  Circuit Breaker — 模拟 OrderAgent 故障")
    print("═" * 56)

    # 将 OrderAgent 标记为 UNHEALTHY，触发路由 fallback
    registry.set_health("OrderAgent", HealthStatus.UNHEALTHY)
    print("  [scenario] OrderAgent → UNHEALTHY")

    ctx    = AgentContext()
    result = await harness.run(router, "我的快递物流怎么查？", ctx)
    print(f"\n  回复 (降级): {result.content}")
    tracer.print_trace(ctx.trace_id)

    # 恢复健康
    registry.set_health("OrderAgent", HealthStatus.HEALTHY)

    # ── 场景 5: 并行扇出 — 同时问多个 agent ─────────────────────
    print(f"\n{'═'*56}")
    print("  场景 5  并行扇出 — runtime.execute_parallel()")
    print("═" * 56)
    print("  [scenario] 同时向 FAQ + Order + Complaint 广播查询")

    ctx_base = AgentContext()
    tasks = [
        (faq_agent,       "退货政策",     ctx_base.child()),
        (order_agent,     "查询我的订单", ctx_base.child()),
        (complaint_agent, "申请退款",     ctx_base.child()),
    ]
    results = await runtime.execute_parallel(tasks)
    for r in results:
        if isinstance(r, Exception):
            print(f"  ✗ error: {r}")
        else:
            print(f"  ✓ [{r.agent_name:<20}] {r.content[:40]}…")

    # ── 场景 6: 工具执行器参数校验 ────────────────────────────────
    print(f"\n{'═'*56}")
    print("  场景 6  ToolExecutor — 参数校验与错误隔离")
    print("═" * 56)

    # 正确调用
    ok_result = await tool_executor.execute(
        "track_logistics", args={"order_id": "2024A001"}
    )
    print(f"  ✓ correct args: {ok_result.content[:50]}…")

    # 缺少必填参数：ToolExecutor 拦截并返回失败结果，不会抛异常拖垮 Agent
    bad_result = await tool_executor.execute(
        "track_logistics", args={}
    )
    print(f"  ✗ missing args: {bad_result.content}")

    # 类型错误：同样被拦截
    type_result = await tool_executor.execute(
        "search_orders", args={"user_id": "U1001", "limit": "five"}
    )
    print(f"  ✗ wrong type:   {type_result.content}")

    # ── 场景 7: MCP 外部工具 ──────────────────────────────────────
    print(f"\n{'═'*56}")
    print("  场景 7  MCP — 调用远程 MCP Server 上的工具")
    print("═" * 56)

    # get_weather 是从外部 MCP Server 镜像到本地 ToolRegistry 的工具
    weather_result = await tool_executor.execute(
        "get_weather", args={"city": "Beijing", "unit": "C"}
    )
    print(f"  ✓ MCP tool result: {weather_result.content}")

    # 缺少必填参数同样会被校验拦截
    bad_weather = await tool_executor.execute("get_weather", args={})
    print(f"  ✗ MCP missing arg: {bad_weather.content}")

    # ── 场景 8: Memory 记忆 ───────────────────────────────────────
    print(f"\n{'═'*56}")
    print("  场景 8  Memory — 跨轮次保存/检索用户偏好")
    print("═" * 56)

    # 第 1 轮：用户告诉系统自己的地址
    ctx_mem = AgentContext()
    print("  [turn 1] 我住在上海")
    result1 = await harness.run(router, "我住在上海", ctx_mem)
    print(f"  回复: {result1.content[:120]}…")

    # 第 2 轮：同一 session，用户没有重复地址，但 Agent 通过 memory 记得
    print("\n  [turn 2] 退货的话运费谁出？")
    result2 = await harness.run(router, "退货的话运费谁出？", ctx_mem)
    print(f"  回复: {result2.content[:120]}…")

    # 直接展示记忆存储内容
    print("\n  [memory dump]")
    recalled = await memory_store.recall("上海", scope=MemoryScope.SESSION, scope_id=ctx_mem.session_id)
    for item in recalled:
        print(f"    - {item.key}: {item.value}")

    # 演示 memory 工具（通过 ToolExecutor）
    save_result = await tool_executor.execute(
        "save_memory",
        args={"key": "language", "value": "chinese", "scope": "session", "scope_id": ctx_mem.session_id},
    )
    print(f"\n  [memory tool] {save_result.content}")

    recall_result = await tool_executor.execute(
        "recall_memory",
        args={"query": "language", "scope": "session", "scope_id": ctx_mem.session_id},
    )
    print(f"  [memory tool] {recall_result.content}")

    # ── 场景 9: Semantic Memory 语义检索 ──────────────────────────
    print(f"\n{'═'*56}")
    print("  场景 9  Semantic Memory — 向量相似度检索")
    print("═" * 56)

    # 使用 MockEmbeddingProvider 演示语义检索架构
    # 真实场景会替换为 OpenAI / HuggingFace 等模型
    semantic_memory = SemanticMemoryStore(embedding_provider=MockEmbeddingProvider(dim=64))

    # 保存几条记忆
    # 注意：MockEmbeddingProvider 是基于 token 哈希的 Demo 模型，
    # 真实语义记忆需要接入 OpenAI / HuggingFace 等真实 Embedding 模型。
    await semantic_memory.save("city", "城市是北京", scope=MemoryScope.USER, scope_id="U1001")
    await semantic_memory.save("food", "食物是火锅", scope=MemoryScope.USER, scope_id="U1001")
    await semantic_memory.save("transport", "交通是地铁", scope=MemoryScope.USER, scope_id="U1001")

    # 用不同但语义相关的 query 检索
    # MockEmbeddingProvider 基于 token 哈希，示例中每个 query 与对应记忆共享关键词
    queries = ["城市", "食物", "交通"]
    for q in queries:
        hits = await semantic_memory.recall(q, scope=MemoryScope.USER, scope_id="U1001", top_k=1)
        if hits:
            print(f"  Query: {q!s:12} → [{hits[0].key}] {hits[0].value}")
        else:
            print(f"  Query: {q!s:12} → (no match)")

    # ── 场景 10: Planner 复杂任务拆解 ────────────────────────────
    print(f"\n{'═'*56}")
    print("  场景 10  Planner — 生产级分层架构")
    print("═" * 56)

    complex_task = "我要出差去北京，帮我查一下北京的天气，再看看我的订单有没有发货"

    print("  [生产级路径] User → RouterAgent → PlannerAgent(PE) → Other Agents")
    ctx_router = AgentContext()
    result_router = await harness.run(router, complex_task, ctx_router)
    print(f"  回复: {result_router.content[:250]}…")
    tracer.print_trace(ctx_router.trace_id)

    print("\n  [ReAct 直接调用] User → PlannerAgent(ReAct) → Other Agents")
    ctx_react = AgentContext()
    result_react = await harness.run(react_agent, complex_task, ctx_react)
    print(f"  回复: {result_react.content[:250]}…")
    tracer.print_trace(ctx_react.trace_id)

    # ── 全局汇总 ──────────────────────────────────────────────────
    print(f"\n{'═'*56}")
    print("  全局汇总")
    print("═" * 56)
    tracer.print_metrics()
    billing.print_report()

    print(f"\n  Runtime pool stats: {runtime.stats}")
    print(f"\n{'═'*56}\n")

    # 关闭 MCP 连接
    await mcp_client.transport.stop()


if __name__ == "__main__":
    asyncio.run(main())
